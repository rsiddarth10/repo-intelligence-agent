Verdict: FAIL
Fingerprint: 525cee1b4ce1025b

## Criteria
Tests are in `tests/test_graph.py`. All 271 unit tests pass and mypy is clean. The live tests were not run.

- F003-AC1: met. Exact targets and externals are asserted for each language. In the eight repositories checked, the unresolved relative imports are images, raw text, JSON or a generated file.
- F003-AC2: met. Exact distances through a cycle and the command output are asserted.
- F003-AC3: met. Lines, scopes, calls, renamed imports, variables, labels and declarations are asserted exactly, and breaking them would fail the tests.
- F003-AC4: not met. The tests assert the exact target or "name only", but no test has two same-named definitions in different callbacks of one file. There the answer is wrong (items 1 and 2).
- F003-AC5: met. The test adds the missing file and deletes the importer on one open index. Repeated with TypeScript, a new `go.mod` and a file replacing an `index` file.
- F003-AC6: met. Exit code 1 and the name in stderr are asserted, and confirmed with the real command.

## Earlier must-fix items
The inputs of all five were indexed again and now give the right answer. One variant of item 1 is left: the same mistake inside a function (item 2 below). No regressions were found in e793a88: the items below gave the same or worse answers at ad6cc4e.

## Must fix

1. JavaScript and TypeScript, `src/repointel/names.py:140` (`resolve`, `LOCAL`) and `:200` (`_top_level`): same-named definitions in different callbacks are treated as one. They have no enclosing symbol, so they share a qualified name. `references.py` finds the right block, but passes on only that name. `refs` then lists all of them as certain targets, although scoping allows one.
   - `r.js`:
     ```
     export function render() {}
     it('a', () => {
       const render = () => 1;
       render();
     });
     it('b', () => {
       const render = () => 2;
       render();
     });
     ```
     `m.js`: `import { render } from './r'; render();`. `refs` prints `of render at r.js:1 or render at r.js:3 or render at r.js:7` for all three uses. The right answers are 1 for `m.js`, 3 for line 4 and 7 for line 8.
   - Definitions in a callback, and methods of an object passed to a call, also count as exports of the file and can replace the real one. `index.js`: `const { list } = require('./users'); register({ list: () => 1 }); module.exports = { list };`. `list()` in a file that requires `./index` is a certain use of `index.js:2`, and `users.js` loses it. The same with `import { format } from './fmt'`, a `const format` in a callback and `export { format }`.
   - Real code: this is the normal shape of a test file. zustand `tests/basic.test.tsx:64` uses the `Counter` of line 56, but five are named (56, 77, 139, 172, 707). In express `test/app.use.js:115`, ten are named for `fn2`. Uses of block-local definitions with several targets, including those of item 2: 62 of 140 in express, 160 of 1055 in axios, 86 of 217 in redux, 61 of 174 in pinia, 121 of 221 in zustand.
2. JavaScript and TypeScript, `src/repointel/names.py:140` (`resolve`, `LOCAL`): a method of an object literal is still a target of a bare name when both are in the same function. This is what is left of the earlier item 1.
   - `export function wrap(store) { const dispatch = () => {}; return { dispatch: (a) => dispatch(a) }; }` on separate lines: the call is linked to the function and to the method that contains it.
   - Real code: redux `src/applyMiddleware.ts:67`, `:70` and `:74` are given as uses of `dispatch` at line 58 or the method at line 67. Only line 58 is possible.

## Notes
- `res.format({ default() {} })` in a file makes that method its default export: `const paint = require('./d'); paint()` is then not linked to `module.exports = draw`. It has the same cause as item 1. In express, 13 uses of `app` count as uses of a `default` method in `examples/error-pages/index.js`.
- `export default { save() {} }` beside `export const save`: `a.save()` on the default import is linked to the constant.
- A method of an anonymous Java class is stored as a function, so an inherited field with its name (`return value;`) is a certain use of it, also from a neighbouring file.
- `infer Item` and `[Item in keyof T]` in TypeScript are linked to an interface `Item`. No case in the five repositories.
- A named function expression that calls itself (`const g = function fact(n) { return fact(n - 1); }`) is linked to an imported `fact`, or is a name match.
- A Java file with a static import from its own nested class lists it as external (guice `JitBindingsTest`).
- Still open from the last round, not blocking: a lazy import with a fallback inside a function, dotted names in `match`, `import static s.C.*`, `export =`, and `global conn` followed by a call.
- 8,646 randomly damaged source files were parsed without a crash.
