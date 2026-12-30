# F007: Proposed fixes with generated tests

## Problem
A suggested fix is only useful if there is proof that it works. The best proof is a test that fails without the change and passes with it.

## Behaviour
`repointel fix <repo> "<bug>"` (or `--issue <number>`) finds the cause as `investigate` does, then has Claude write a fix and tests for it. The result is a patch. With `--test-command`, the program runs the new tests without and with the fix in a temporary copy, and lets Claude correct itself. With `--pr`, a verified fix to a GitHub repository is opened as a draft pull request.

## Acceptance criteria
- **F007-AC1** The proposal contains at least one source change and at least one test. If one is missing, Claude is asked for it once, and then the command fails with a clear message.
- **F007-AC2** The user's files are never modified. The output is a patch that `git apply` accepts, including for new files, files with Windows line endings, and files without a final newline.
- **F007-AC3** Edits are limited to ordinary paths inside the repository. Secrets, ignored files, dot-folders such as `.git` and `.github`, and overwriting a file that Claude can't see are refused.
- **F007-AC4** The repository's code runs only when `--test-command` is given, in a temporary copy, without the API and GitHub credentials in its environment, and with a time limit. Without it, the result says the tests were not run.
- **F007-AC5** A fix is "verified" only if the test command fails with just the new tests and succeeds once the fix is added. Otherwise Claude sees the output and may correct the proposal twice; what remains unproven is reported and the exit code is non-zero.
- **F007-AC6** If the test command already fails on the unchanged code, the command stops before calling Claude. This check doesn't apply when `{tests}` in the command limits it to the new test files.
- **F007-AC7** `--pr` requires a GitHub URL and a verified fix. It pushes one commit to a new branch and opens a draft pull request that explains the change, links the issue, states how it was verified, and notifies nobody by accident.
- **F007-AC8** `--output` saves the patch to a file, and `--json` includes the patch and the verification result.

## Out of scope
Sandboxing the test command (it runs with the user's rights), forks, and merging.
