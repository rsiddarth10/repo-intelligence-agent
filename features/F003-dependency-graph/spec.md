# F003: Dependency graph

## Problem
Understanding or changing code means knowing what it uses and what uses it. Text search can't answer "what breaks if I change this?"

## Behaviour
Indexing also records which files import which, and where each symbol is used. `repointel deps <path> <file>` shows what a file imports and what depends on it. `repointel refs <path> <symbol>` shows where a symbol is defined and every place that uses it.

## Acceptance criteria
- **F003-AC1** Imports between files of the repository are resolved for Python (absolute, relative, `src` layout), JavaScript and TypeScript (relative paths, missing extensions, `index` files, `require`, re-exports), Go (module path from `go.mod`) and Java. Imports of outside packages are listed as external.
- **F003-AC2** `deps` lists direct imports, external packages, and every file that depends on the given one directly or indirectly with its distance. Import cycles are handled.
- **F003-AC3** `refs` lists definitions and uses with file, line and the enclosing function. Calls are told apart from other uses, and the definition itself is not a use. Both `total` and `Cart.total` are accepted. Renamed imports are followed, and variables, labels and member declarations that share the name are not uses.
- **F003-AC4** When several symbols share a name, a use is linked to the definition it can only mean, found by following imports and re-exports, and `refs` says which one. Uses that certainly mean something else, such as `sys.exit` for `Context.exit`, are left out. When more than one is possible, or none is visible, the use is marked as matched by name only.
- **F003-AC5** The graph follows edits: adding a missing file resolves imports that pointed to it, and deleting a file removes its links.
- **F003-AC6** An unknown file or symbol gives a clear error and a non-zero exit code.

## Out of scope
Type inference and inheritance (so a method called on a variable, or inherited from another class, is a name match only), dynamic imports with computed names, and TypeScript path aliases.
