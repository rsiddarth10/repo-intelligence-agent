Verdict: FAIL
Fingerprint: de2b41a4c25afd29

## Criteria
Tests are in `tests/test_graph.py`. All unit tests and the live test pass, and mypy is clean. Every item under Must fix was reproduced by indexing the files shown.

- F003-AC1: met. Exact targets and externals are asserted for each language. In the six repositories checked for this, the only unresolved relative imports are images.
- F003-AC2: met. Exact distances through a cycle and the command output are asserted.
- F003-AC3: not met. The tests are real, but definitions, labels and type parameters are reported as uses (items 2, 3, 4), and quoted annotations are missing (item 5).
- F003-AC4: not met. The tests assert the exact target or "name only" for each line, but there are wrong certain links (items 1, 2, 4).
- F003-AC5: met. The test adds the missing file and deletes the importer on one open index.
- F003-AC6: met. Exit code 1 and the name in stderr are asserted.

## Earlier must-fix items
All 9 are fixed; each input was indexed again. In gson, 551 of the 616 uses of `Gson` are now linked. The aliased `createStore` uses in zustand's tests are listed as name matches. The items below are not regressions from the latest commit: they are older gaps that earlier rounds did not report.

## Must fix

1. JavaScript and TypeScript, `src/repointel/names.py:207` (`_bare`): methods and function values in an object literal count as variables that bare names can reach. `{ toggle() {} }` only creates a member, so `toggle(...)` never means it. The result is a wrong certain link, and the real use is lost.
   - `actions.js`: `export const toggle = id => ({ id });`. `m.js`: `import { toggle } from './actions'; const map = dispatch => ({ toggle: id => dispatch(toggle(id)) });`. The call is linked to `map.toggle` itself, and `refs` gives no use of `actions.toggle` there. The same with `return { save: () => save() }` in a hook.
   - Globals too: `export default { fetch(req) { return fetch(req.url); } };` links the inner `fetch` to the method. `const dialog = { open() {} }; open('/x');` links to `dialog`'s method.
   - Related: a function declared inside a callback loses to an import. `import { render } from './r'; it('x', () => { const render = () => 1; render(); });` is linked to `r.js`.
   - Real code: redux `examples/todos/src/containers/VisibleTodoList.js:24`, axios `tests/unit/adapters/basicAuth.test.js:51`; for the callback, redux `test/typescript/actionCreators.test-d.ts:23`.
2. Java, `src/repointel/references.py:116` (`LABELS`): the key of an annotation argument is treated as a use. `element_value_pair` is missing.
   - `class User { @Column(name = "user_name") private String name; String name() { return name; } }`: line 2 is a certain use of `User.name`. In any other class, every `@Column(name = ...)` or `@Table(name = ...)` is a name match for it.
   - Real code: gson `ExposeFieldsTest.java:134` and `:137` are certain links from `@Expose(deserialize = false)` to a method in an unrelated anonymous class; guice `BindingAnnotationTest.java:143`.
3. JavaScript, `src/repointel/references.py:490` (`not_uses`): the name of a function expression is reported as a use of the definition it belongs to. AC3 says the definition itself is not a use.
   - `exports.total = function total() {};`, `module.exports = function total() {};` and `const total = function total() {};` each list their own line as a use, linked as certain in these three cases. `res.total = function total() {}` gives a name match.
   - `Foo.prototype.total = function total() {}` is linked as certain to another `total` in the same file.
   - Real code: 50 definitions in express and 9 in axios; for example `refs res.status` lists its own definition at `lib/response.js:63`.
4. TypeScript, Java and Python 3.12, `src/repointel/references.py:70` (`BINDINGS`): type parameters are not treated as local names.
   - `i.ts`: `export interface Item {}`. `m.ts`: `import { Item } from './i'; function f<Item>(x: Item): Item { return x; }`. The type parameter is a certain use of the interface. The same for `interface Store<State> { get(): State }` beside `interface State`, for `class Box<Item> { Item x; }` in Java, and for `def f[T](x: T)` beside `class T`.
   - Real code: `Store` in pinia `packages/pinia/src/types.ts:166` and `:178`, 11 certain links in gson and 14 in guice. Most other type parameters that share a name with a definition become false name matches.
5. Python, `src/repointel/references.py:485` (`extract`): quoted annotations are ignored, so the use is silently missing.
   - `if TYPE_CHECKING: from c import Cart`, `def f(c: 'Cart'): pass`, `def g() -> "Cart": pass`, `def h(x: Optional['Cart']): pass`: `refs Cart` lists nothing.
   - This is the usual form for imports under `TYPE_CHECKING` and for a class that mentions itself. Names of the package's own definitions in quoted annotations: 332 in rich, 135 in pydantic, 98 in huggingface_hub, 69 in typer. `refs Align` in rich misses `align.py:87`, `:109` and `:131`.

## Notes
- A lazy import with a fallback inside a function is missing: `def f():` with `try: from lib import load` / `except ImportError: load = None`, then `load()`. The same after `load = wrap(load)`. At the top of a file it works. It did not occur for a package's own definitions in the 15 Python packages measured.
- Dotted names in `match` are read as bare names: `case ast.Name():` in a file that imports its own `Name` is a certain use of that `Name`, and otherwise a name match. 57 dotted patterns in 4 of 15 packages; none was linked wrongly.
- Java classes nested in a neighbouring file are visible by their short name: `import java.util.*; Entry e;` can link to another file's `Cache.Entry`. Among the links sampled in gson and guice, most that are not type parameters or annotation keys are right through inheritance; a wrong one is gson `MapTest.java:515`.
- `E = ssl.SSLError` with `class E` as the fallback is a certain use of the class (urllib3 `BaseSSLError`, 10 uses; also filelock `unlink_path`).
- A file that imports itself under `if __name__ == "__main__"` turns all uses of that name into name matches (rich `Live`).
- `global conn` followed by a call of `conn` in the same function hides the call.
- `export = Cart` is not followed: `import Cart = require('./c')` gives a name match, and under another name the use is missing. The same for `export default memo(Card)` imported under another name.
- Name matches although only one meaning is possible: `import static s.C.*` in Java, a Go package whose name differs from its folder (`go-cart`), functions in a TypeScript namespace, `datetime.now()` after `from datetime import datetime`.
- `close()` in a Java inner class that extends another class is linked to the outer class, even if the superclass defines it.
- `import utils` in `scripts/m.py` still prefers the `utils.py` at the root; a certain use and a name match on one line are still shown as one certain use.
- Checked against what Python resolves at runtime for click, rich, requests, fsspec, typer, urllib3, anyio, packaging, pydantic, Pillow, httpx2, filelock, tqdm, huggingface_hub and pytest, and by sampling or measuring mux, pflag, gson, guice, express, axios, redux, pinia, zustand and spring-petclinic.
