Verdict: PASS
Fingerprint: 6290cb5cca981f2c

## Criteria
Tests are in `tests/test_graph.py`. All 280 unit tests pass and mypy is clean. The live tests were not run.

- F003-AC1: met. The `test_F003_AC1_*` tests assert exact target files and external packages for Python, JavaScript, TypeScript, Go and Java.
- F003-AC2: met. `test_F003_AC2_dependents_include_distance_and_survive_cycles` asserts exact distances through a cycle, and `test_F003_AC2_AC3_commands_print_the_graph` the command output.
- F003-AC3: met. Lines, scopes, calls, short and qualified names, renamed imports, variables, labels and declarations are asserted exactly.
- F003-AC4: met. The tests assert the exact target or "name only". `test_F003_AC4_same_name_in_one_file` covers what was missing in the last round; most of its cases fail against the code before 8b64163.
- F003-AC5: met. `test_F003_AC5_graph_follows_edits` adds a missing file and deletes an importer. On redux, mux and zustand, an index updated through many additions and deletions had the same contents as a new one.
- F003-AC6: met. Exit code 1 and the name in stderr are asserted, and confirmed with the real command.

## Earlier must-fix items
Both are fixed.

- Item 1: `r.js`/`m.js`, `users.js`/`index.js` and the `format` example give the one right target for each use. In express, `test/app.use.js:115` leads only to the `fn2` of line 97.
- Item 2: `wrap`/`dispatch` leads only to the function. redux `src/applyMiddleware.ts:67`, `:70` and `:74` lead only to line 58.

## How it was checked
- 8b64163 against e793a88 on ten repositories: no answer changed for Go and Java. In JavaScript and TypeScript, 618 answers were narrowed, and 27 went from a definition to a name match. Those looked at were wrong links before, or a constant taken from `slice.actions`.
- Certain links in express, redux, zustand, axios and pinia against the TypeScript compiler: about 9,100 agree directly. The other 1,110 differ almost only because the compiler stops at `module.exports = ...` or at the key of an exported object. After filtering those out by pattern, two were left: one is right (a dynamic import), the other is the `AxiosError` note below.
- Python (typer, click, rich and this project) against jedi: 5,173 agree and 31 differ. The ones looked at are properties, where jedi names the assignment.
- 7,386 randomly damaged JavaScript, TypeScript, Go and Java files were parsed without a crash.

## Must fix
None.

## Notes
- `function load() {} load(); run(() => { const { load } = require('./b'); load(); });`: a `require` in a callback counts for the whole file, so the first call is linked to `b.js`. No case in the five repositories.
- `export default { save() {} }` beside `export const save`: `a.save()` on the default import is linked to the constant (known from the last round).
- axios `index.d.cts:781`: `typeof AxiosError` is linked to the type of that name, not the class.
- Name matches although only one meaning is possible: functions in a TypeScript namespace, `export * as ns`, `module.exports` inside a function that wraps the file (linked before 8b64163), `exports.back()` in its own file, two local functions of the same name on one line, and Java classes of the same package in `src/main` and `src/test`.
- A local overloaded function is linked to its first signature only.
- Two commands that create the same index for the first time at once: one can fail with "table meta already exists". This code is already on main.
- Not checked again from the last round: anonymous Java classes, `infer Item`, named function expressions that call themselves, and the older open points listed there.
