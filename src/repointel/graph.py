"""Resolve imports to files, and answer questions about who uses what."""

import posixpath
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath

from repointel.parsing import language_of
from repointel.references import BARE, MEMBER, OWN, enclosing

JS_SUFFIXES = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
# TypeScript is imported under the name of the JavaScript it compiles to.
JS_COMPILED = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}


class Resolver:
    """Map an import, as written, to files of the repository."""

    def __init__(self, files: set[str], go_modules: dict[str, str]) -> None:
        self.files = files
        # Innermost modules first, because one repository can hold several.
        self.go_modules = dict(sorted(go_modules.items(), key=lambda item: -len(item[1])))
        self.by_folder: dict[str, list[str]] = defaultdict(list)
        self.java_by_name: dict[str, list[str]] = defaultdict(list)
        for path in sorted(files):
            self.by_folder[posixpath.dirname(path)].append(path)
            if path.endswith(".java"):
                self.java_by_name[PurePosixPath(path).stem].append(path)

    def resolve(self, path: str, module: str, names: tuple[str, ...]) -> list[str]:
        """Target files, or nothing when the import is external."""
        language = language_of(path)
        if language == "python":
            found = self._python(path, module, names)
        elif language == "go":
            found = self._go(module)
        elif language == "java":
            found = self._java(module, names)
        else:
            found = self._javascript(path, module)
        return [target for target in dict.fromkeys(found) if target != path]

    def _python(self, path: str, module: str, names: tuple[str, ...]) -> list[str]:
        folder = posixpath.dirname(path)
        dots = len(module) - len(module.lstrip("."))
        parts = [p for p in module.lstrip(".").split(".") if p]
        if dots:
            for _ in range(dots - 1):
                if not folder:
                    return []
                folder = posixpath.dirname(folder)
            roots = [folder]
        else:
            # The top level, `src`, and every folder above the file (and its `src`) can be on Python's path.
            roots = ["", "src"]
            while folder:
                # Inside a package, `import types` means the standard library, not a neighbour.
                if posixpath.join(folder, "__init__.py") not in self.files:
                    roots.append(folder)
                roots.append(posixpath.join(folder, "src"))
                folder = posixpath.dirname(folder)
        for root in roots:
            base = posixpath.join(root, *parts)
            # `from package import module` names a file; `from module import thing` doesn't.
            submodules = [t for n in names if (t := self._python_module(posixpath.join(base, n)))]
            own = self._python_module(base)
            if own or submodules:
                named_all = len(submodules) == len(names) and names
                return submodules if named_all or not own else [own, *submodules]
        return []

    def _python_module(self, base: str) -> str | None:
        candidates = (f"{base}.py", posixpath.join(base, "__init__.py"), f"{base}.pyi")
        return next((c for c in candidates if c in self.files), None)

    def _javascript(self, path: str, module: str) -> list[str]:
        if not module.startswith("."):
            return []
        base = posixpath.normpath(posixpath.join(posixpath.dirname(path), module))
        base = "" if base == "." else base  # `require("..")` from a folder at the top
        stem, suffix = posixpath.splitext(base)
        candidates = [base, *(stem + s for s in JS_COMPILED.get(suffix, ()))]
        candidates += [base + s for s in JS_SUFFIXES]
        candidates += [posixpath.join(base, "index" + s) for s in JS_SUFFIXES]
        return [c for c in candidates if c in self.files][:1]

    def _go(self, module: str) -> list[str]:
        for folder, name in self.go_modules.items():
            if module == name or module.startswith(name + "/"):
                package = posixpath.normpath(posixpath.join(folder, module[len(name) + 1 :]))
                package = "" if package == "." else package
                return [
                    p
                    for p in self.by_folder.get(package, [])
                    if p.endswith(".go") and not p.endswith("_test.go")
                ]
        return []

    def _java(self, module: str, names: tuple[str, ...]) -> list[str]:
        if names == ("*",):
            suffix = module.replace(".", "/")
            package = [
                p
                for folder, paths in self.by_folder.items()
                if folder == suffix or folder.endswith("/" + suffix)
                for p in paths
                if p.endswith(".java")
            ]
            if package:
                return package  # otherwise `shop.Cart.*` names the classes nested in Cart
        parts = module.split(".")
        # `import shop.Cart.Item` names a class nested in Cart.java.
        for length in range(len(parts), 0, -1):
            suffix = "/".join(parts[:length]) + ".java"
            for p in self.java_by_name.get(parts[length - 1], []):
                if p == suffix or p.endswith("/" + suffix):
                    return [p]
        return []


@dataclass(frozen=True)
class Definition:
    path: str
    start: int
    end: int
    kind: str
    qualname: str


@dataclass(frozen=True)
class Reference:
    """A use of a name, with the definitions it leads to: none when only the name matched."""

    path: str
    line: int
    scope: str
    is_call: bool
    targets: tuple[Definition, ...]

    @property
    def linked(self) -> bool:
        return bool(self.targets)


@dataclass(frozen=True)
class FileDependencies:
    imports: list[tuple[int, str]]  # (line, file)
    external: list[str]
    dependents: list[tuple[int, str]]  # (distance, file)


def _family(path: str) -> str | None:
    """Languages that can call each other directly."""
    language = language_of(path)
    return "javascript" if language in {"typescript", "tsx"} else language


class Graph:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def has_file(self, path: str) -> bool:
        return self.db.execute("SELECT 1 FROM files WHERE path = ?", (path,)).fetchone() is not None

    def dependencies(self, path: str) -> FileDependencies:
        imports = self.db.execute(
            "SELECT min(line), target FROM links WHERE path = ? AND target IS NOT NULL"
            " GROUP BY target ORDER BY 1, 2",
            (path,),
        ).fetchall()
        external = self.db.execute(
            "SELECT DISTINCT module FROM links WHERE path = ? AND target IS NULL ORDER BY module",
            (path,),
        )
        return FileDependencies(imports, [m for (m,) in external], self._dependents(path))

    def _dependents(self, path: str) -> list[tuple[int, str]]:
        """Files that import this one, directly or through others, nearest first."""
        distance = {path: 0}
        frontier = [path]
        while frontier:
            following = []
            for current in frontier:
                rows = self.db.execute(
                    "SELECT DISTINCT path FROM links WHERE target = ? ORDER BY path", (current,)
                )
                for (importer,) in rows:
                    if importer not in distance:
                        distance[importer] = distance[current] + 1
                        following.append(importer)
            frontier = following
        return sorted((d, p) for p, d in distance.items() if d)

    def definitions(self, symbol: str) -> list[Definition]:
        """Definitions of `total`, `Cart.total`, or any longer qualified name."""
        rows = self.db.execute(
            'SELECT path, start, "end", kind, qualname FROM symbols WHERE name = ?'
            " ORDER BY path, start",
            (symbol.rpartition(".")[2],),
        )
        found = [Definition(*row) for row in rows]
        return [d for d in found if d.qualname == symbol or d.qualname.endswith("." + symbol)]

    def references(self, symbol: str) -> list[Reference]:
        """Uses of a symbol, leaving out those that clearly belong to a namesake."""
        name = symbol.rpartition(".")[2]
        wanted = set(self.definitions(symbol))
        by_path: dict[str, set[Definition]] = defaultdict(set)
        for definition in self.definitions(name):
            by_path[definition.path].add(definition)
        links = self._visible_files()
        families = {_family(d.path) for d in wanted}
        found: dict[tuple[str, int, str], Reference] = {}
        rows = self.db.execute(
            "SELECT path, line, scope, is_call, access FROM uses WHERE name = ?"
            " ORDER BY path, line",
            (name,),
        )
        for path, line, scope, is_call, access in rows:
            if _family(path) not in families:
                continue
            own = by_path.get(path, set())
            package = own.union(*(ds for p, ds in by_path.items() if _same_package(p, path)))
            imported = set().union(*(by_path[p] for p in links[path] & by_path.keys()))
            candidates = _candidates(
                language_of(path), name, scope, access, own, package, imported - package
            )
            # `x.save()` beside an unrelated `save` can still be any class's method.
            certain = access != MEMBER or not candidates <= package
            if candidates and certain and not candidates & wanted:
                continue  # this use belongs to a different definition of the same name
            targets = candidates if candidates <= wanted else set()
            _add(found, path, line, scope, is_call, targets)
        for path, line, scope, is_call, target in self._default_imports(name):
            if targets := {d for d in by_path[target] & wanted if d.qualname == name}:
                _add(found, path, line, scope, is_call, targets)
        return [found[key] for key in sorted(found)]

    def _default_imports(self, name: str) -> list[tuple[str, int, str, int, str]]:
        """Uses of a default export under the name its importer chose."""
        return self.db.execute(
            "SELECT DISTINCT uses.path, uses.line, scope, is_call, target FROM defaults"
            " JOIN links ON links.target = defaults.path"
            " JOIN uses ON uses.path = links.path AND uses.name = links.local"
            " WHERE defaults.name = ?1 AND links.local NOT IN ('', ?1) AND access = ?2",
            (name, BARE),
        ).fetchall()

    def _visible_files(self) -> dict[str, set[str]]:
        """What each file imports, also through files that only pass on their own imports."""
        links: dict[str, set[str]] = defaultdict(set)
        for path, target in self.db.execute("SELECT path, target FROM links WHERE target NOT NULL"):
            links[path].add(target)
        for targets in list(links.values()):
            pending = [t for t in targets if PurePosixPath(t).stem in {"__init__", "index"}]
            while pending:
                passed_on = links.get(pending.pop(), set()) - targets
                targets |= passed_on
                pending += [t for t in passed_on if PurePosixPath(t).stem in {"__init__", "index"}]
        return links


def _add(
    found: dict[tuple[str, int, str], Reference],
    path: str,
    line: int,
    scope: str,
    is_call: int,
    targets: set[Definition],
) -> None:
    """Record a use, merging it with others of the same name on the same line."""
    if earlier := found.get((path, line, scope)):
        is_call, targets = is_call or earlier.is_call, targets | {*earlier.targets}
    ordered = tuple(sorted(targets, key=lambda d: (d.path, d.start)))
    found[path, line, scope] = Reference(path, line, scope, bool(is_call), ordered)


def _same_package(path: str, other: str) -> bool:
    """Whether the files see each other without an import, as in Go and Java."""
    return language_of(path) in {"go", "java"} and (
        posixpath.dirname(path) == posixpath.dirname(other)
    )


def _candidates(
    language: str | None,
    name: str,
    scope: str,
    access: str,
    own: set[Definition],
    package: set[Definition],
    imported: set[Definition],
) -> set[Definition]:
    """The definitions a use can refer to, or none when only the name is known.

    `own` are those in the same file, and `package` adds the files seen without an import.
    """
    if access in {BARE, OWN}:
        # The nearest enclosing definition wins. A bare name never means a method.
        reachable = {d for d in own if access == OWN or d.kind != "method"}
        for qualname in [*(f"{outer}.{name}" for outer in enclosing(scope)), name]:
            if nearest := {d for d in reachable if d.qualname == qualname}:
                return nearest
    if access == BARE:
        # Java imports nested classes by their short name.
        return {
            d
            for d in package | imported
            if d.qualname == name or (language == "java" and d.kind != "method")
        }
    if language in {"python", "go", "java"}:
        # `x.total` is never a function of the package it is written in.
        package = {d for d in package if "." in d.qualname}
    return package | imported
