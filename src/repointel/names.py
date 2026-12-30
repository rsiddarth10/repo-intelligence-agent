"""Work out which definition a name refers to, by following imports and exports."""

import posixpath
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath

from repointel.parsing import language_of
from repointel.references import BARE, DEFAULT, EVERY, OWN, WHOLE, enclosing

CONTAINERS = {"class", "interface", "enum", "type"}


@dataclass(frozen=True)
class Definition:
    path: str
    start: int
    end: int
    kind: str
    qualname: str


@dataclass(frozen=True)
class _Module:
    """An imported module: its files, or none when it is outside the repository."""

    files: tuple[str, ...]


class Names:
    """Answers are a set of definitions, empty when a name certainly means something outside the
    repository, or None when there is no telling."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db
        self.bindings: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for path, local, module, original in db.execute(
            "SELECT path, local, module, original FROM bindings"
        ):
            self.bindings[path][local].append((module, original))
        self.targets: dict[tuple[str, str], list[str]] = defaultdict(list)
        for path, module, target in db.execute(
            "SELECT DISTINCT path, module, target FROM links WHERE target IS NOT NULL"
        ):
            self.targets[path, module].append(target)
        self.neighbours: dict[tuple[str, str | None], list[str]] = defaultdict(list)
        for (path,) in db.execute("SELECT path FROM files"):
            if language_of(path) in {"go", "java"}:
                self.neighbours[posixpath.dirname(path), language_of(path)].append(path)
        self._symbols: dict[str, dict[str, list[Definition]]] = {}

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

    def resolve(
        self, path: str, name: str, scope: str, access: str, holder: str
    ) -> set[Definition] | None:
        if access == BARE:
            return self._bare(path, name, scope)
        if access == OWN:
            return self._own(path, name, scope)
        return self._member(path, holder, name) if holder else None

    def _in_file(self, path: str) -> dict[str, list[Definition]]:
        """The definitions of a file by the last part of their name."""
        if path not in self._symbols:
            found: dict[str, list[Definition]] = defaultdict(list)
            for name, *rest in self.db.execute(
                'SELECT name, path, start, "end", kind, qualname FROM symbols WHERE path = ?',
                (path,),
            ):
                found[name].append(Definition(*rest))
            self._symbols[path] = found
        return self._symbols[path]

    def _top_level(self, path: str, name: str) -> set[Definition]:
        """What a file defines under this name for others. Java finds nested classes too."""
        java = language_of(path) == "java"
        return {
            d
            for d in self._in_file(path).get(name, ())
            if d.kind != "method" and (java or d.qualname == name)
        }

    def _bare(self, path: str, name: str, scope: str) -> set[Definition] | None:
        own = self._in_file(path).get(name, [])
        for outer in enclosing(scope):
            # Methods need an object, except in the body of their class.
            in_class = self._is_class(path, outer) and outer == scope
            if inner := {
                d
                for d in own
                if d.qualname == f"{outer}.{name}" and (d.kind != "method" or in_class)
            }:
                return inner
        if name in self.bindings[path] and self._imported(path, name):
            return self._through_import(path, name)
        if here := self._top_level(path, name):
            return here
        beside: set[Definition] = set()
        for neighbour in self._package(path):
            beside |= self._top_level(neighbour, name)
        return beside or self._through_stars(path, name, set()) or None

    def _imported(self, path: str, name: str) -> bool:
        return any(module for module, _ in self.bindings[path][name])

    def _through_import(self, path: str, name: str) -> set[Definition] | None:
        """What an imported name stands for."""
        found: set[Definition] = set()
        outside = True
        for module, original in self.bindings[path][name]:
            files = self.targets.get((path, module), [])
            outside = outside and not files
            for file in files:
                found |= self._exported(file, original, set())
        return found if found or outside else None

    def _through_stars(self, path: str, name: str, seen: set[tuple[str, str]]) -> set[Definition]:
        found: set[Definition] = set()
        for module, _ in self.bindings[path].get(EVERY, ()):
            for file in self.targets.get((path, module), ()):
                found |= self._exported(file, name, seen)
        return found

    def _exported(self, file: str, name: str, seen: set[tuple[str, str]]) -> set[Definition]:
        """What importing `name` from a file gives, also when the file only passes it on."""
        if (file, name) in seen or name == WHOLE:
            return set()
        seen.add((file, name))
        if language_of(file) == "java":  # static imports take methods
            return set(self._in_file(file).get(name, ()))
        if here := self._top_level(file, name):
            return here
        found: set[Definition] = set()
        for module, original in self.bindings[file].get(name, ()):
            for target in self.targets.get((file, module), ()) if module else (file,):
                found |= self._exported(target, original, seen)
        return found or self._through_stars(file, name, seen)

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
        if name in self.bindings[path] and self._imported(path, name):
            return self._through_import(path, name)  # a static import in Java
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

    def _member(self, path: str, holder: str, name: str) -> set[Definition] | None:
        found = self._object(path, holder)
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

    def _object(self, path: str, holder: str) -> _Module | set[Definition] | None:
        """What `a.Cart` means here: a module, or definitions."""
        if holder in self.bindings[path] and (
            module := self._as_module(path, self.bindings[path][holder])
        ):
            return module
        outer, _, last = holder.rpartition(".")
        if not outer:
            return self._bare(path, holder, "")
        found = self._object(path, outer)
        if found == _Module(()):
            return found
        return self._member(path, outer, last)

    def _as_module(self, path: str, origins: list[tuple[str, str]]) -> _Module | None:
        files: list[str] = []
        for module, original in origins:
            targets = self.targets.get((path, module), [])
            if original not in {WHOLE, DEFAULT}:
                # `from package import module` names a file.
                targets = [t for t in targets if original in _module_names(t)]
                if not targets or language_of(path) != "python":
                    return None
            files += targets
        if files and all(original == DEFAULT for _, original in origins):
            exported = {d for f in files for d in self._exported(f, DEFAULT, set())}
            if any(d.kind in CONTAINERS for d in exported):
                return None  # `Cart.total` where the default export is the class Cart
        return _Module(tuple(files))


def _module_names(path: str) -> set[str]:
    file = PurePosixPath(path)
    return {file.parent.name} if file.stem == "__init__" else {file.stem}
