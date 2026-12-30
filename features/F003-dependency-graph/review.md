Verdict: FAIL
Fingerprint: 6dea02ef6932a13c

## Criteria
Tests are in `tests/test_graph.py`. All unit and live tests pass. Every item under Must fix was reproduced by indexing the files shown.

- F003-AC1: met. Exact targets and externals are asserted for each language, including root folders, nested modules, `import x = require` and commented dynamic imports. In mux, pflag, gson, express, redux and zustand, the only unresolved relative imports are images.
- F003-AC2: met. Exact distances through a three-file cycle and the command output are asserted.
- F003-AC3: not met. The tests are real, but ordinary uses disappear (items 1-7).
- F003-AC4: not met. Wrong certain links (items 1, 3, 4), uses left out that don't certainly mean something else (items 1-3, 5), and Java classes that are never linked (item 8).
- F003-AC5: met. The test adds the missing file and deletes the importer on one open index.
- F003-AC6: met. Exit code 1 and the name in stderr are asserted.

## Earlier must-fix items
The inputs of all 11 are fixed, checked through the new tests or by indexing them again. Item 3 below is a new input for the old item 8, and item 6 for the old item 5.

The spec revision is sound and hides none of the defects below. One point needs care: "TypeScript path aliases" being out of scope excuses not linking those uses, but not hiding them (item 5).

## Must fix

Wrong links and missing uses, `src/repointel/names.py`

1. `_bare` (line 116): an import inside one function applies to the whole file.
   - `impl.py`: `def load(): pass`. `m.py`: `def load():` with `from impl import load` and `return load()` in it, then `def main(): load()`. The call in `main` is reported as a certain call of `impl.load`; it is `m.load`.
   - With an outside module the uses vanish: `def join(a): pass`, `def f():` with `from os.path import join` in it, `def g(): return join('b')`. `refs join` lists nothing.
   - The same in JavaScript with `const { load } = require('./impl')` inside `function load()`.
   - Real code: click `termui.py:393`, rich `console.py:578` and `:798`, fsspec `http_sync.py:924-927`.
2. `_bare` (line 116): an import hides a definition of the same name in the same file, so fallbacks have no uses. `try: from functools import cache` / `except ImportError: def cache(f): return f`, then `cache(g)`: `refs cache` doesn't list it. The same with `if sys.version_info >= ...: from enum import StrEnum` / `else: class StrEnum(str)`. When the import is inside the repository, the use is given to the import only, as certain, although both are possible. Real code: `refs SOCKSProxyManager` in requests and `refs _deprecated` in packaging list no uses.
3. `_own` (line 176): `self.x` and `this.x` are looked up among the imports. This is right for a static import in Java and wrong everywhere else.
   - `from utils import render`, `class V(View)` with `self.render()`: a certain call of `utils.render`. `self.render = 1` is linked too.
   - `from time import sleep`, `class V(Base)` with `self.sleep()`, where `Base.sleep` is in the repository: not listed.
   - JavaScript: `import { get } from './lib'; class A extends B { f() { this.get(); } }` is a certain call of `lib.get`.
   - Real code: `refs res.send` in express misses all four `this.send(...)` calls in `lib/response.js`, because the file also has `const send = require('send')`.
4. `_exported` (line 146), through `_through_import`: a module is taken for the class or function of the same name inside it. `pkg/Image.py`: `class Image`, `def open()`. `pkg/m.py`: `from . import Image`, `Image.open()`. Line 2 is reported as a certain use of the class `Image`; it is the module. The same with `from commands import deploy` and `deploy.other()`. In Pillow this gives hundreds of wrong links; for example, `refs Image` lists `BdfFontFile.py:75` and `:87`.
5. `_through_import` (line 128) and `_as_module` (line 217): an import that couldn't be resolved counts as certainly outside the repository, so its uses are hidden. Path aliases and a package importing itself by name are normal in TypeScript, and `refs` then says that nothing uses the symbol.
   - `src/lib/api.ts`: `export function save() {}`; `src/m.ts`: `import { save } from '@/lib/api'; save();`. `refs save` lists nothing. The same with `import * as api from '@/lib/api'`, `import Button from '@/components/Button'`, `'src/lib/api'` and `'@acme/ui'` in a monorepo.
   - Python: `python/pkg/lib.py` with `def total()`, and `tests/t.py` with `from pkg.lib import total`. Nothing is listed.
   - Real code: the tests of zustand import from `zustand/vanilla`. 361 uses of names that zustand defines are hidden, among them most uses of `createStore` in its tests.
   - Unless the import is known to be outside (a relative path that has no file, the standard library, a package that nothing in the repository matches), these should be name matches.

Missing uses, `src/repointel/references.py`

6. `_exports` (line 284): a rename in a CommonJS export is not followed, and the use disappears. `lib.js`: `function total() {}`, `module.exports = { sum: total };`. `m.js`: `const { sum } = require('./lib'); sum();`. `refs total` doesn't list the call. The same with `lib.sum()`, `exports.sum = total`, `module.exports.sum = total`, and `export default { remove: del }` used as `api.remove()`.
7. `LABELS` (line 115, `"pair": "key"`): the key of a Python dictionary is an expression, not a label. `from e import NotFound`, `H = {NotFound: 404}`: `refs NotFound` lists nothing. The same for functions as keys. Real code: every entry of `CLI_ERROR_MAPPINGS` in huggingface_hub `cli/_errors.py`, and the encoder table in pydantic `deprecated/json.py`.

Java

8. `_exported` (line 150): an imported class with a constructor is never linked. `s/Cart.java`: `public class Cart { public Cart() {} }`. `t/M.java`: `import s.Cart; class M { Cart c; }`. The use is "name match only", because the constructor `Cart.Cart` counts as a second possible definition; without the constructor it is linked. The import leaves only one meaning. In gson, 612 of the 616 uses of `Gson` are name matches. This is an unlinked use rather than a wrong one, but it affects most Java classes and contradicts AC4 directly.
9. `extract` (line 531): a Java method reference is hidden by a variable of the same name. `int total = items.stream().mapToInt(Item::total).sum();` lists no use of `Item.total`. The same with a parameter: `f(List<User> us, String name) { us.stream().map(User::name); }`. `method_reference` is missing from `MEMBERS`, so `total` is treated as a bare name.

## Notes
- `Item::total` and `this::total` without such a variable are name matches, although `Item.total` is the only possible meaning. Fixing item 9 through `MEMBERS` solves this too.
- Java tests in `src/test/java/s` don't see the package-private or public classes in `src/main/java/s` as neighbours, because packages are compared by folder. Those uses are name matches.
- What an outside function returns can be the repository's own object: `copy.copy(self).render()`, `typing.cast(Cart, x).total()` and `_.find(carts, f).total()` are left out instead of being name matches. It did not occur for a repository class in the Python packages tried.
- `from pkg import utils, load`: `load` is also looked up in `pkg/utils.py`. If both define it, the use is a name match; if `pkg/__init__.py` only has a variable of that name, it is wrongly linked to `utils`.
- `import utils` in `scripts/m.py` prefers `utils.py` at the root to `scripts/utils.py`; Python does the opposite for scripts.
- `from os import path; path.join()` is a name match for `join`, while `os.path.join()` is left out.
- `import pkg.sub` then `pkg.run()`, and `import * as` re-exported under a name, are name matches.
- `this.save()` in an object literal inside a class, and `self.save()` in a class nested in a method, are linked to the outer class.
- A certain use and a name match on one line are shown as one certain use.
- `<a>` and `<main>` in JSX are name matches for functions called `a` and `main`.
- Checked against what Python resolves at runtime for click, rich, requests, fsspec, typer, urllib3, anyio, packaging, huggingface_hub, pydantic, pytest, Pillow, httpx2, filelock, tqdm, anthropic and numpy. Apart from the patterns above, the remaining differences were conditional definitions, `__module__` rewriting and C functions.
