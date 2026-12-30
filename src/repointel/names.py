"""Work out which definition a name refers to, by following imports and exports."""

import posixpath
import re
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from pathlib import PurePosixPath

from repointel.parsing import language_of
from repointel.references import BARE, DEFAULT, EVERY, LOCAL, OWN, WHOLE, enclosing

NODE_MODULES = {
    "assert",
    "async_hooks",
    "buffer",
    "child_process",
    "cluster",
    "console",
    "constants",
    "crypto",
    "dgram",
    "dns",
    "domain",
    "events",
    "fs",
    "http",
    "http2",
    "https",
    "inspector",
    "module",
    "net",
    "os",
    "path",
    "perf_hooks",
    "process",
    "punycode",
    "querystring",
    "readline",
    "repl",
    "stream",
    "string_decoder",
    "sys",
    "timers",
    "tls",
    "tty",
    "url",
    "util",
    "v8",
    "vm",
    "wasi",
    "worker_threads",
    "zlib",
}
CONTAINERS = {"class", "interface", "enum", "type"}


@dataclass(frozen=True)
class Definition:
    path: str
    start: int
    end: int
    kind: str
    qualname: str


# Stands beside a definition that may not be the one in use.
_ALTERNATIVE = Definition("", 0, 0, "", "")


@dataclass(frozen=True)
class _Module:
    """An imported module: its files, or none when it is outside the repository."""

    files: tuple[str, ...]


class Names:
    """Answers are a set of definitions, empty when a name certainly means something outside the
    repository, or None when there is no telling."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db
        # (file, function) -> local name -> [(module, original name)]
        self.bindings: dict[tuple[str, str], dict[str, list[tuple[str, str]]]] = {}
        for path, scope, local, module, original in db.execute(
            "SELECT path, scope, local, module, original FROM bindings"
        ):
            here = self.bindings.setdefault((path, scope), {})
            here.setdefault(local, []).append((module, original))
        self.targets: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for path, module, target, part in db.execute(
            "SELECT DISTINCT path, module, target, part FROM links WHERE target IS NOT NULL"
        ):
            self.targets[path, module].append((target, part))
        self.neighbours: dict[tuple[str, str | None], list[str]] = defaultdict(list)
        for (path,) in db.execute("SELECT path FROM files"):
            if language_of(path) in {"go", "java"}:
                self.neighbours[posixpath.dirname(path), language_of(path)].append(path)
        self._symbols: dict[str, dict[str, list[Definition]]] = {}
        self._local: set[Definition] = set()  # of the files in _symbols

    @staticmethod
    def family(path: str) -> str | None:
        """Languages that can call each other directly."""
        language = language_of(path)
        return "javascript" if language in {"typescript", "tsx"} else language

    def renamed(self, name: str) -> set[str]:
        """Every name that an import or export may have given to something called `name`."""
        given: dict[str, set[str]] = defaultdict(set)
        for by_local in self.bindings.values():
            for local, origins in by_local.items():
                for _, original in origins:
                    given[original].add(local)
        found, pending = {name}, [name]
        while pending:
            new = given[pending.pop()] - found - {EVERY}
            found |= new
            pending += new
        return found

    def stands_for(self, path: str, local: str, name: str) -> bool:
        """Whether a file imports `name` as `local`, wherever from."""
        return name != DEFAULT and any(
            original == name
            for (file, _), names in self.bindings.items()
            if file == path
            for _, original in names.get(local, ())
        )

    def resolve(
        self, path: str, name: str, scope: str, access: str, holder: str
    ) -> set[Definition] | None:
        if access == BARE:
            return self._bare(path, name, scope)
        if access == OWN:
            return self._own(path, name, scope)
        if access == LOCAL:
            return self._at(path, holder)
        return self._member(path, holder, name, scope) if holder else None

    @cached_property
    def _repository_names(self) -> set[str]:
        """Names of folders, files and packages. An import that mentions one may be internal."""
        found: set[str] = set()
        for (path,) in self.db.execute("SELECT path FROM files"):
            file = PurePosixPath(path)
            found.update(file.parts[:-1])
            found.add(file.name.partition(".")[0])
        for (text,) in self.db.execute(
            "SELECT text FROM chunks WHERE path = 'package.json' OR path LIKE '%/package.json'"
        ):
            if match := re.search(r'"name"\s*:\s*"([^"]+)"', text):
                found.update(_segments(match[1]))
        return found

    def _is_outside(self, path: str, module: str) -> bool:
        """Whether an import that leads to no file certainly leaves the repository."""
        if module.startswith("."):
            return False  # a missing file
        language = language_of(path)
        first = module.partition("." if language == "python" else "/")[0]
        if language == "java":
            return True  # the package and class would have been found
        if language == "python":
            return first in sys.stdlib_module_names or first not in self._repository_names
        if language == "go" and "." not in first:
            return True
        if module.startswith("node:") or first in NODE_MODULES:
            return True
        return not self._repository_names & set(_segments(module))

    def _origins(self, path: str, scope: str, name: str) -> list[tuple[str, str]]:
        """The imports of a name directly in this function, or in the file itself."""
        return [o for o in self.bindings.get((path, scope), {}).get(name, ()) if o[0]]

    def _sources(self, path: str, module: str, original: str) -> tuple[list[str], list[str]]:
        """Files in which to look the name up, and files that the name stands for itself."""
        targets = self.targets.get((path, module), [])
        modules = [t for t, part in targets if part and part == original]
        files = [t for t, part in targets if not part]
        # A package can define or import something with the name of one of its files.
        files += [p for t in modules if (p := _package_file(t)) != path and p not in files]
        return files, modules

    def _in_file(self, path: str) -> dict[str, list[Definition]]:
        """The definitions of a file by the last part of their name."""
        if path not in self._symbols:
            found: dict[str, list[Definition]] = defaultdict(list)
            for name, is_local, *rest in self.db.execute(
                'SELECT name, is_local, path, start, "end", kind, qualname FROM symbols'
                " WHERE path = ?",
                (path,),
            ):
                found[name].append(Definition(*rest))
                if is_local:
                    self._local.add(found[name][-1])
            self._symbols[path] = found
        return self._symbols[path]

    def _at(self, path: str, place: str) -> set[Definition]:
        """The definition that `total@4` stands for."""
        name, _, line = place.partition("@")
        here = {d for d in self._in_file(path).get(name, ()) if d.start == int(line)}
        # `const save = ...` and `{ save() {} }` can start on the same line.
        return {d for d in here if d.kind != "method"} or here

    def _top_level(self, path: str, name: str) -> set[Definition]:
        """What a file defines under this name for others. Java finds nested classes too."""
        java = language_of(path) == "java"
        return {
            d
            for d in self._in_file(path).get(name, ())
            if d.kind != "method" and (java or d.qualname == name) and d not in self._local
        }

    def _bare(self, path: str, name: str, scope: str) -> set[Definition] | None:
        own = self._in_file(path).get(name, [])
        for outer in [*enclosing(scope), ""]:
            if outer:
                # Methods need an object, except in the body of their class.
                in_class = outer == scope and self._is_class(path, outer)
                here = {
                    d
                    for d in own
                    if d.qualname == f"{outer}.{name}"
                    and d not in self._local
                    and (d.kind != "method" or (in_class and not _is_constructor(d)))
                }
            else:
                here = self._top_level(path, name)
            if origins := self._origins(path, outer, name):
                imported = self._through_imports(path, origins)
                if not here or language_of(path) != "python":
                    return imported
                # `try: from x import f` with `def f` as the fallback: it can be either.
                return imported | here if imported else None
            if here:
                return here
        beside: set[Definition] = set()
        for neighbour in self._package(path):
            beside |= self._top_level(neighbour, name)
        return beside or self._through_stars(path, name, set()) or None

    def _through_imports(self, path: str, origins: list[tuple[str, str]]) -> set[Definition] | None:
        """What an imported name stands for."""
        found: set[Definition] = set()
        elsewhere = False
        for module, original in origins:
            files, modules = self._sources(path, module, original)
            exported = {d for f in files for d in self._exported(f, original, set())}
            if exported:
                found |= exported
            elif modules or (not files and self._is_outside(path, module)):
                elsewhere = True  # a file or something external, so none of the definitions
            else:
                return None
        return None if found and elsewhere else found

    def _through_stars(self, path: str, name: str, seen: set[tuple[str, str]]) -> set[Definition]:
        found: set[Definition] = set()
        for module, _ in self._origins(path, "", EVERY):
            for file, _ in self.targets.get((path, module), ()):
                found |= self._exported(file, name, seen)
        return found

    def _exported(self, file: str, name: str, seen: set[tuple[str, str]]) -> set[Definition]:
        """What importing `name` from a file gives, also when the file only passes it on."""
        if (file, name) in seen or name == WHOLE:
            return set()
        seen.add((file, name))
        if language_of(file) == "java":  # static imports take methods
            return {d for d in self._in_file(file).get(name, ()) if not _is_constructor(d)}
        if self.family(file) == "javascript":
            return self._exported_javascript(file, name, seen)
        if here := self._top_level(file, name):
            fallback = language_of(file) == "python" and self._origins(file, "", name)
            return here | {_ALTERNATIVE} if fallback else here
        return self._passed_on(file, name, seen) or self._through_stars(file, name, seen)

    def _passed_on(self, file: str, name: str, seen: set[tuple[str, str]]) -> set[Definition]:
        """What a name that the file imports stands for."""
        found: set[Definition] = set()
        for module, original in self._origins(file, "", name):
            for target in self._sources(file, module, original)[0]:
                found |= self._exported(target, original, seen)
        return found

    def _exported_javascript(
        self, file: str, name: str, seen: set[tuple[str, str]]
    ) -> set[Definition]:
        """An export can have another name than the thing in the file that it stands for."""
        found: set[Definition] = set()
        for module, original in self.bindings.get((file, ""), {}).get(name, ()):
            if module:
                continue
            if "@" in original:
                found |= self._at(file, original)
            else:
                found |= self._top_level(file, original) or self._passed_on(file, original, seen)
        return (
            found
            or self._top_level(file, name)
            or self._passed_on(file, name, seen)
            or self._through_stars(file, name, seen)
        )

    def _package(self, path: str) -> list[str]:
        """Files that are visible without an import, as in Go and Java."""
        return self.neighbours.get((posixpath.dirname(path), language_of(path)), [])

    def _is_class(self, path: str, qualname: str) -> bool:
        return any(
            d.qualname == qualname and d.kind in CONTAINERS
            for d in self._in_file(path).get(qualname.rpartition(".")[2], ())
        )

    def _own(self, path: str, name: str, scope: str) -> set[Definition] | None:
        """A member of the class the code is in. Inherited ones can't be told."""
        for outer in enclosing(scope):
            if self._is_class(path, outer) and (found := self._members(path, outer, name)):
                return found
        if language_of(path) == "java" and (origins := self._origins(path, "", name)):
            return self._through_imports(path, origins)  # a static import
        return None

    def _members(self, path: str, owner: str, name: str) -> set[Definition]:
        # In Go, a type's methods can be in any file of its package.
        files = self._package(path) if language_of(path) == "go" else [path]
        return {
            d
            for file in files
            for d in self._in_file(file).get(name, ())
            if d.qualname == f"{owner}.{name}"
        }

    def _member(self, path: str, holder: str, name: str, scope: str) -> set[Definition] | None:
        found = self._object(path, holder, scope)
        if isinstance(found, _Module):
            exported: set[Definition] = set()
            for file in found.files:
                exported |= self._exported(file, name, set())
            return exported if exported or not found.files else None
        members: set[Definition] = set()
        for owner in found or ():
            if owner.kind in CONTAINERS:
                members |= self._members(owner.path, owner.qualname, name)
        return members or None

    def _object(self, path: str, holder: str, scope: str) -> _Module | set[Definition] | None:
        """What `a.Cart` means here: a module, or definitions."""
        if holder.endswith("()"):
            made = self._object(path, holder[:-2], scope)
            # Creating a Cart gives a Cart, but any other function can return anything.
            return None if isinstance(made, _Module) else made
        for level in [*enclosing(scope), ""]:
            if origins := self._origins(path, level, holder):
                if module := self._as_module(path, origins):
                    return module
                break
        outer, _, last = holder.rpartition(".")
        if not outer and "@" in holder:
            return self._at(path, holder)
        if not outer:
            return self._bare(path, holder, scope)
        found = self._object(path, outer, scope)
        if found == _Module(()):
            return found
        return self._member(path, outer, last, scope)

    def _as_module(self, path: str, origins: list[tuple[str, str]]) -> _Module | None:
        found: list[str] = []
        outside = False
        for module, original in origins:
            files, modules = self._sources(path, module, original)
            if original in {WHOLE, DEFAULT}:
                modules = files
                if not files and not self._is_outside(path, module):
                    return None
                outside = outside or not files
            elif not modules or any(self._exported(f, original, set()) for f in files):
                return None
            found += modules
        if found and outside:
            return None
        if found and all(original == DEFAULT for _, original in origins):
            exported = {d for f in found for d in self._exported(f, DEFAULT, set())}
            if any(d.kind in CONTAINERS for d in exported):
                return None  # `Cart.total` where the default export is the class Cart
        return _Module(tuple(found))


def _package_file(module: str) -> str:
    """The `__init__.py` of the package that a Python file is in."""
    file = PurePosixPath(module)
    folder = file.parent.parent if file.stem == "__init__" else file.parent
    return (folder / "__init__.py").as_posix()


def _is_constructor(definition: Definition) -> bool:
    """`Cart.Cart` in Java."""
    outer, _, name = definition.qualname.rpartition(".")
    return definition.kind == "method" and outer.rpartition(".")[2] == name


def _segments(module: str) -> list[str]:
    """`lib` and `api` in `@/lib/api`."""
    return [s for s in re.split(r"[/@~#$]+", module) if s]
