Verdict: FAIL
Fingerprint: be62ff7e764ebaac

## Criteria
All tests are in `tests/test_graph.py`. Every item under Must fix was reproduced by indexing the files shown.

- F003-AC1: not met. The tests assert exact targets and externals for each language and would catch breakage of what they cover, but items 1-4 fail.
- F003-AC2: met. Exact distances are asserted through a three-file cycle, and the command output is checked.
- F003-AC3: not met. The tests are real, but uses are missed or invented (items 8-14).
- F003-AC4: not met. Tests only cover namesakes in different, imported files and not the cases in items 5-7.
- F003-AC5: met. The test adds the missing file and deletes the importer on one open index; every update resolves all imports again.
- F003-AC6: met. Exit code 1 and the name in stderr are asserted. Also checked by hand with empty, folder, `../x` and `Cart.` arguments.

The race fix in `search.py`/`index.py` is correct, and its test re-indexes during a search, which would raise `TypeError` without the fix.

## Must fix

Import resolution (`src/repointel/graph.py`)

1. `graph.py:76` (`_javascript`): imports of the repository root folder are external. `index.js` plus `test/a.js` containing `require('..')` gives `.. (external)`. The same happens for `require('../')`, and for `require('.')` or `require('./')` in a root file. `normpath` returns `.`, so the candidate is `./index.js`, which never matches a stored path.
2. `graph.py:55-58` (`_python`): inside a package, a standard library import resolves to a sibling of the same name. `pkg/__init__.py`, `pkg/logging.py`, `pkg/b.py` containing `import logging` gives `pkg/b.py` -> `pkg/logging.py`. Python 3 never does this for a file imported as part of a package. On the real click package, `import types` in `core.py`, `utils.py` and others links to `click/types.py`; huggingface_hub links `dataclasses` to its own `dataclasses.py`. This also makes the dependents wrong.
3. `references.py:119` (`_imports_at`): TypeScript `import a = require('./a');` is not recorded at all, neither as a file nor as external.
4. `graph.py:96` (`_java`): a wildcard import of a class's nested classes is external. `com/x/A.java` with a nested class, and `import com.x.A.*;` elsewhere, gives `com.x.A (external)`.

Linking uses to definitions (`src/repointel/graph.py:218`, `references`)

5. Links are decided by file, not by symbol, so namesakes in one file are all reported as certain. `m.py`: `class A` and `class B`, each with `save`; `u.py`: `from m import B` then `B().save()`. `refs A.save` lists `u.py:2` as a linked call. With `self.save()` in both classes, `refs A.save` also lists the call in `B.y` as linked. In click, `refs Command.invoke` lists the `self.invoke` of `Context.forward` as linked. Ambiguous uses should be marked as matched by name only, as already happens when both files are imported.
6. A definition in the same file hides the imported one completely.
   - `base.py`: `class Base` with `save`; `sub.py`: `from base import Base`, `class Sub(Base)` whose `save` calls `super().save()`, and `def go(): Base().save()`. `refs Base.save` lists nothing. `refs Sub.save` lists both calls as linked.
   - Go and Java have the same problem with the current package, which is visible without an import. `a/x.go` defines `S.Save`; `a/y.go` imports package `b` (which has `T.Save`) and calls `s.Save()` on an `S`. `refs S.Save` lists nothing and `refs T.Save` lists the call as linked. Java: `p/M.java` imports `q.B` and calls `new A().save()` with `A` in package `p`; same result.
7. The output never says which definition a use is linked to. `a.py` and `b.py` each define `run`; `ua.py` imports it from `a`, `ub.py` from `b`. `refs run` prints both definitions and then both calls without a distinction, and no other query separates top-level namesakes. AC4 requires the link to a definition to be visible.

Uses that are missed (`src/repointel/references.py`, `extract`)

8. Names bound in a class body are treated as local variables of its methods. `from lib import total`, then `class R:` with `total = 0` (or a dataclass field `total: int`) and a method calling `total()`: the call is not listed. Also missed: `total = total()` in the class body.
9. A name taken from a `require` or `import()` inside a function counts as an unrelated local variable. `function f() { const { total } = require('./lib'); return total(); }` lists no use in that file; the same with `await import('./lib.js')`.
10. Renamed imports other than `import { a as b }` are not followed. `const { total: t } = require('./lib'); t();` misses the call. So does `import paint from './d'; paint();` where `d.ts` has `export default function draw() {}`.
11. Go: `total := total()` drops the call, although the right side refers to the function. A `total := 2` inside an `if` block also drops a later `total()` outside that block.
12. JavaScript private methods: `class A { #total() {} f() { this.#total(); } }` gives a definition for `refs "#total"` but no use. `private_property_identifier` is missing from `IDENTIFIERS`.

Uses that are wrong (`src/repointel/references.py`)

13. Calls are misclassified. Java `new Outer.Inner()` is a call of `Outer` and a plain use of `Inner`, the reverse of the truth. Go `Map[int](1)` is a plain use, while `Map(1)` is a call.
14. Variables, labels and declarations that share a name are listed as uses, and as linked when the definition is visible. Each was tested with a function `total` (`Total` in Go) in the index:
    - Java: `for (int total : xs) g(total);`, `total -> total + 1`, `(total, b) -> total + 1`, `catch (Exception total)`, `try (R total = o())`. Both the variable and its uses are listed.
    - JavaScript: `function f({ total = 1 }) { return total; }`, `function g({ a: total }) { return total; }`, `catch (total) { log(total) }`.
    - Go: the struct field `Total int` and the key in `C{Total: 1}`.
    - TypeScript: `interface C { total: number }`, `type T = { total: string }`, the class field `total = 1`, and the enum member `total`.

## Notes
- A relative import whose file is missing, not indexed (`./x.css`) or the file itself (`from .live import Live` in rich's `live.py`) is shown as `(external)`. "not found" would be more accurate.
- Re-exports are only followed through `index` and `__init__` files. `export * from './draw'` in `api.ts` leaves users of `api` as name matches only.
- Module-level variables are not tracked, so `[deco for deco in x]` at the top of a file that defines `deco` is a linked use.
- Java `super()` and `this()` constructor calls are not listed as uses.
- On click, rich and huggingface_hub, all 9,883 attribute calls that Python's own parser finds were extracted with the right line and marked as calls. Indexing 294 files took 5 seconds.
