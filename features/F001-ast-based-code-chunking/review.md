Verdict: FAIL
Fingerprint: 72a77e982ec0b1c1

## Criteria
- F001-AC1: not met. `tests/test_chunking.py` compares exact symbol sets for all five languages, but has no TypeScript decorators, no comment above a class's first Python method, and no class expressions. All three give wrong results (Must fix 1-3).
- F001-AC2: not met. The tests cover top-level functions well, but a short function nested in a long one is split (Must fix 4).
- F001-AC3: met. `test_F001_AC3_chunks_cover_every_line_once` checks text, overlap and coverage on ten sources, including CRLF and two functions on one line.
- F001-AC4: met. `test_F001_AC4_unparseable_files_still_produce_chunks` covers syntax errors, invalid UTF-8, an unknown language and deep nesting; it fails if chunking raises or returns nothing.
- F001-AC5: not met. The tests cover the listed cases, and the symbolic link test ran here rather than being skipped. Ignored files, private keys and lock files still get through (Must fix 5-7).
- F001-AC6: met. The tests check the exact output, and the exit code and message for a missing folder. Passing a file instead of a folder also exits 1 (checked by hand).

## Must fix
1. `src/repointel/parsing.py:120` (`_first_line`): TypeScript method and field decorators on their own line are siblings of the method, and are not included. For `@Get()` on line 2 and `foo() {` on line 3, `C.foo` starts at 3. With `/** doc */`, `@Post()`, `bar() {}` on lines 7-9, `C.bar` starts at 9, losing the doc comment too. In a class over 40 lines, such as an Angular or NestJS one, each decorator becomes a separate chunk labelled as the class.
2. `src/repointel/parsing.py:120` (`_first_line`): a comment directly above the first definition in a Python body is not included. In `class C:` / `# Explains f.` / `def f(self):`, `C.f` starts at 3, not 2. The same happens inside functions and `if` blocks. The comment also leaks into the class signature (`class C: # Explains f.`).
3. `src/repointel/parsing.py:80` (`_definition`): JavaScript class expressions are not reported. `const Cart = class { total() {} }` gives no `Cart`, and its method is reported as function `total` instead of method `Cart.total`. `module.exports = class E {...}` also loses `E`. Functions assigned to a property (`exports.foo = function () {}`, `Foo.prototype.bar = function () {}`), usual in CommonJS code, are not reported either.
4. `src/repointel/chunking.py:67`: long functions are cut every 120 lines regardless of functions nested in them. A 143-line `outer` with a 31-line `helper` on lines 112-142 gives chunks 1-120 and 121-143, so `helper` is split although it fits the limit.
5. `src/repointel/discover.py:46`: any git failure falls back to walking the folder, which reads ignored files. With git reporting "detected dubious ownership" (a repository owned by another user; simulated with `GIT_TEST_ASSUME_DIFFERENT_OWNER=1`), the ignored `ignored.py` was chunked with no warning. Fall back only when the folder is not in a git repository; otherwise stop with an error.
6. `src/repointel/discover.py:20`: private keys are recognised by file name only. A file named `deploy_key` containing `-----BEGIN RSA PRIVATE KEY-----` was chunked. `.git-credentials`, `.envrc`, `.env-prod`, `key.ppk`, `secret.yaml` and `terraform.tfvars` also got through.
7. `src/repointel/discover.py:16`: generated lock files `bun.lock`, `pdm.lock`, `deno.lock`, `flake.lock`, `npm-shrinkwrap.json` and `packages.lock.json` are chunked.

## Notes
- Long runs of `//` comments take quadratic time in `_first_line`: 3,000 lines took 1.0 s, 6,000 took 4.0 s, and a 60,000-line file (420 KB, under the size limit) had not finished after about 170 s. Deep nesting is similar: 5,000 nested functions took 15 s.
- Methods declared in Go interfaces and TypeScript interfaces, TypeScript `abstract` methods and `declare function` are not reported, while Java interface methods are. The spec doesn't say which is intended.
- A file with any line over 5,000 bytes is left out entirely and silently. The spec lists only a file size limit.
