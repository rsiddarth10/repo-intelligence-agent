Verdict: FAIL
Fingerprint: 15d58388922791d9

## Criteria
Tests are in `tests/test_graph.py`. All unit tests and the live test pass. Every item under Must fix was reproduced by indexing the files shown.

- F003-AC1: not met. The tests assert exact targets and externals for each language, but items 1 and 2 fail.
- F003-AC2: met. Exact distances through a three-file cycle and the command output are asserted.
- F003-AC3: not met. The tests are real, but items 3, 4 and 5 fail.
- F003-AC4: not met. The tests cover methods and functions sharing a name, but not names imported from elsewhere, module-qualified names, or methods a class inherits (items 6-11).
- F003-AC5: met. The test adds the missing file and deletes the importer on one open index.
- F003-AC6: met. Exit code 1 and the name in stderr are asserted. Empty and `../x` arguments to `deps` also fail cleanly.

## Earlier must-fix items
All 14 are fixed for the inputs they gave, checked through the new tests or by indexing them again. Items 3, 4 and 6-11 below are other inputs in the same areas.

The spec revision hides none of the defects below: the revised AC3 and AC4 are stricter than before, and none of these cases is in Out of scope. Leaving out re-exports through ordinary files is a real limitation but a safe one, because those uses are still shown as name matches.

## Must fix

Imports

1. `references.py:171` (`_imports_at`): a dynamic import with a webpack comment is not recorded at all, neither as a file nor as external. `a.js`: `const A = () => import(/* webpackChunkName: "b" */ './b');` with `b.js` present. `deps a.js` is empty and `deps b.js` shows no user. The comment counts as an argument.
2. `graph.py:12` (`JS_SUFFIXES`): `.d.ts` is tried before `.js`, also for JavaScript importers. `b.js`, `b.d.ts` and `a.js` with `require('./b')`: `a.js` is linked to `b.d.ts`, and `deps b.js` says nothing uses it.

Uses

3. `references.py:370` (`extract`): variables outside a named function are listed as uses.
   - `lib.py`: `def total()` and `def other()`; `m.py`: `from lib import other`, `total = other()`, `print(total)`, `def f(): return total`. `refs total` lists lines 2, 3 and the use in `f`, all linked to `lib.py`. The same happens with `const total = ...` at the top of a JavaScript file and `var Total = 1` in Go, as name matches.
   - `describe('x', function () { var total = 1; use(total); });` lists both, because `var` resets the block to the whole file.
   - Go `const total = 1` inside a function is listed and linked, because `const_spec` is not in `BINDINGS`.
4. `references.py:294` (`_member_access`): Java field accesses are listed as uses of a method of the same name. `class B { private String name; B name(String name) { this.name = name; return this; } }`: `refs name` lists line `this.name = name` as a linked use. The same goes for `int total() { return this.total; }` and `o.total`. In Java, a method is only reached by a call or `::`.
5. `graph.py:240-262`: a rename in a re-export is not followed, and the use disappears. `pkg/__init__.py`: `from .core import run as start`; `m.py`: `from pkg import start`, `start()`. `refs run` lists nothing. The same with `export { draw as paint } from './d'` in `ui/index.ts` and `paint()` in a file importing it from `./ui`.

Links

6. `graph.py:305` (`_candidates`, bare names): a bare name is linked to any imported file that defines it, whatever the import says.
   - `util.py` defines `join`, `open` and `x`; `m.py`: `from os.path import join`, `from util import x`, `join()`, `open('f')`. Both calls are reported as certain calls of `util.py`. The same in JavaScript with `import { join } from 'path'`.
   - `a.py` and `b.py` both define `run`; `m.py`: `from a import run`, `from b import other`, `run()`. It can only mean `a.run`, but it is given both.
7. `graph.py:312-315` (`_candidates`, `x.name`): the module in front of the name is ignored.
   - Go: `a/a.go` defines `New`; `main.go` imports `m/a` and `errors`, and calls `a.New()` and `errors.New("x")`. Both are reported as certain calls of `a.New`. The same with `strings.Join`.
   - Go or Python: with `a` and `b` both imported and both defining `New` or `run`, `a.New()` and `b.New()` are each given both definitions. Each can only mean one. The same with `import * as lib from './lib'`.
   - JavaScript: `export function keys() {}` and `Object.keys({})` in one file gives a linked call of `keys`.
   - Real code: in click, `refs Context.exit` lists `core.py:1649`, which is `sys.exit(rv)`. 45 linked uses in click have an external module in front of the name.
8. `graph.py:299-315` (`_candidates`, own members): when a class doesn't define the member itself, the use is linked to unrelated code as certain.
   - `from threading import Thread`, `class Server` with `start`, `class W(Thread)` whose `go` calls `self.start()`: a linked call of `Server.start`. With a function `def start()` instead of `Server`, it is linked to that function.
   - `a.py`: `class U` with a method `name`; `m.py` imports `a`, and its `class P` does `self.name = name`: a linked use of `U.name`.
   - Java: `A.close` in a package, and `class B extends ext.Base` in the same package calling `close()`: a linked call of `A.close`.
9. `references.py:403`: a renamed import used inside a function with the original name is linked to that function. `m.py`: `from lib import total as _total`, `def total(): return _total()`. The call is linked to `m.py`, so `refs` never shows that `lib.total` is used. The same with `import { get as _get }` in JavaScript.
10. `graph.py:299-304`: a JavaScript object method hides an import of the same name. `import { save } from './api'; export default { methods: { save() { return save(); } } };` links the call to the object method, and not to `api.js`. A bare name never means an object's method, as is already handled for classes.
11. `graph.py:233` and `cli.py:170`: an ambiguous use is not marked when the short name is asked for. `a.py`: `class A` with `save`; `b.py`: `class B` with `save`; `u.py` imports both and calls `x.save()`. `refs save` prints `call in f of A.save at a.py:2 or B.save at b.py:2`, without "name match only"; `refs A.save` does mark it. AC4 asks for the mark whenever more than one definition is possible. In click, 201 of 1,462 linked uses have several targets (some are overloads of one function, which are fine).

## Notes
- `d.get(1)` on a plain parameter, in a file whose class `S` has `get`, is shown as a certain call of `S.get`. The receiver is unknown, so "name match only" would be more honest and fits the Out of scope text. The existing test expects a link for `A().save()`, where the receiver is known.
- Python `match` captures (`case [total, 1]`) and Go `case total := <-ch` are listed as uses.
- `<Card>` and `</Card>` on different lines are listed as two uses.
- `` import(`./b`) `` with a plain template string is not recorded.
- Java and Go files of one package use each other without an import, so `deps` doesn't show that relation.
- `refs` reads all links for each query; one query is fast enough on the packages tried.
- Real packages: the resolved imports of click, requests, rich, huggingface_hub and fsspec (366 files) match an independent check with Python's own parser exactly.
