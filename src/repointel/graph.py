"""Resolve imports to files, and answer questions about who uses what."""

import posixpath
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath

from repointel.names import Definition, Names
from repointel.parsing import language_of
from repointel.references import FIELD

# Declarations come last: the code is more useful than its types.
JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".d.ts")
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

    def resolve(self, path: str, module: str, names: tuple[str, ...]) -> dict[str, str]:
        """Target files, or nothing when the import is external.

        The value is the imported name where that is a file: `b` in `from a import b` for a/b.py.
        """
        language = language_of(path)
        if language == "python":
            return {t: n for t, n in self._python(path, module, names).items() if t != path}
        if language == "go":
            found = self._go(module)
        elif language == "java":
            found = self._java(module, names)
        else:
            found = self._javascript(path, module)
        return {target: "" for target in found if target != path}

    def _python(self, path: str, module: str, names: tuple[str, ...]) -> dict[str, str]:
        folder = posixpath.dirname(path)
        dots = len(module) - len(module.lstrip("."))
        parts = [p for p in module.lstrip(".").split(".") if p]
        if dots:
            for _ in range(dots - 1):
                if not folder:
                    return {}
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
            submodules = {
                t: n for n in names if (t := self._python_module(posixpath.join(base, n)))
            }
            own = self._python_module(base)
            if own or submodules:
                named_all = len(submodules) == len(names) and names
                return submodules if named_all or not own else {own: "", **submodules}
        return {}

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
        """Uses of a symbol, leaving out those that clearly belong to something else."""
        name = symbol.rpartition(".")[2]
        wanted = set(self.definitions(symbol))
        names = Names(self.db)
        families = {names.family(d.path) for d in wanted}
        found: dict[tuple[str, int, str], Reference] = {}
        for local in sorted(names.renamed(name)):
            rows = self.db.execute(
                "SELECT path, line, scope, is_call, access, holder FROM uses WHERE name = ?",
                (local,),
            )
            for path, line, scope, is_call, access, holder in rows:
                if names.family(path) not in families:
                    continue
                candidates = names.resolve(path, local, scope, access, holder)
                if access == FIELD and all(d.kind == "method" for d in candidates or wanted):
                    continue
                if candidates is None:
                    if local != name and not names.stands_for(path, local, name):
                        continue
                elif not candidates & wanted:
                    continue
                # Overloads count as one definition.
                certain = candidates and len({(d.path, d.qualname) for d in candidates}) == 1
                _add(found, path, line, scope, is_call, candidates or set() if certain else set())
        return [found[key] for key in sorted(found)]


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
