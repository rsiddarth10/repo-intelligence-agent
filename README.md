# Repository Intelligence Agent

`repointel` indexes a code repository and answers questions about it, investigates bugs and proposes tested fixes. Every citation in an answer is checked by the program, not just by the model.

```
$ repointel ask https://github.com/pallets/itsdangerous "How are expired signatures detected?"
```

## What it does

- **Structure-aware chunks.** Code is split along functions, methods and classes using tree-sitter. Supports Python, JavaScript, TypeScript, Go and Java; other text files are split by lines.
- **Dependency graph.** Which files import which, what depends on a file, and where a symbol is defined and used.
- **Hybrid search.** BM25 and local embeddings, combined with reciprocal rank fusion. Exact names come first.
- **Agentic navigation.** Claude explores with read-only tools: search, read, follow symbols, follow imports.
- **Checked evidence.** A citation counts only if the file and lines exist and Claude was shown them. The rest is marked `NOT VERIFIED`.
- **GitHub.** Use a repository URL instead of a folder, and an issue number instead of a bug description.
- **Tested fixes.** Claude writes a fix with tests. The program can prove it: the tests must fail without the fix and pass with it.

## Set up

Needs Python 3.11 or newer, and git.

```
git clone https://github.com/rsiddarth10/repo-intelligence-agent
cd repo-intelligence-agent
python -m venv .venv
.venv/Scripts/activate        # on Linux and macOS: source .venv/bin/activate
pip install -e .
```

`ask`, `investigate` and `fix` use the Claude API and need credentials:

```
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

For private repositories, sign in with `gh auth login` or set `GITHUB_TOKEN`.

## Commands

`<repo>` is a folder or a GitHub URL.

| Command | What it does | Uses Claude |
| --- | --- | --- |
| `repointel index <repo>` | Build or update the index. The commands below also do this, except `chunks`. | |
| `repointel search <repo> "<query>"` | Find code by name, keyword or meaning | |
| `repointel deps <repo> <file>` | What a file imports, and what depends on it | |
| `repointel refs <repo> <symbol>` | Where a symbol is defined and used | |
| `repointel chunks <repo>` | List the chunks | |
| `repointel ask <repo> "<question>"` | Answer a question with evidence | yes |
| `repointel investigate <repo> "<bug>"` | Find the root cause of a bug, or of `--issue 12` | yes |
| `repointel fix <repo> "<bug>"` | Propose a fix with tests, as a patch | yes |
| `repointel ui` | Use all of these from a web page | |

Useful options: `--no-vectors` skips the embedding model (a download of about 70 MB on first use), `--ref` selects a branch, tag or commit of a GitHub repository, and `--json` gives machine-readable output. `--help` lists the rest.

### In the browser

`repointel ui` opens a page on this computer with a form for each command, live progress and readable results. Only this computer can reach it, and only through the address it prints, which contains a secret for that session. The page can't open pull requests; use `fix --pr` for that. Stop it with Ctrl+C.

### Proving a fix

```
repointel fix https://github.com/you/shop --issue 12 --test-command "python -m pytest {tests}" --pr
```

`{tests}` stands for the new test files. Leave it out to run the whole suite, which also catches regressions. The command runs in a temporary copy, first with only the new tests and then with the fix. Both runs start from the same files; anything a test keeps elsewhere, such as in a database, is not reset. `--pr` opens a draft pull request if that proves the fix. The test command is quoted there, so keep passwords out of it.

Python projects that are installed in editable mode import the original code instead of the copy, so the fix would look unproven. Set `PYTHONPATH` in the test command, or install the copy with `--setup-command`.

## What to know before using it

- **Your code and Claude.** `ask`, `investigate` and `fix` send the excerpts Claude looks at to the Claude API. They use Claude Opus 5.6, which requires 30-day data retention. Indexing and search stay on your computer.
- **Secrets.** Ignored files, likely secret files and files containing private keys are never indexed. Secrets pasted into ordinary code are not detected.
- **`--test-command` runs the repository's code** with your rights, including tests Claude just wrote. It is not a sandbox, so use it only on repositories you trust.
- **Checked is not the same as right.** The program checks that cited lines exist and were read. Whether they support the claim is yours to judge.
- **References are matched by name**, helped by imports and scopes, without type inference. Uncertain matches are labelled.
- Indexes, downloaded repositories and the model are kept in `~/.cache/repointel`, or in `REPOINTEL_HOME`.

## Development

```
pip install -e ".[dev]"
pytest -m "not live" -n 4     # no network or API key needed
pytest -m live                # downloads a model and a public repository
ruff check . && ruff format --check . && mypy
npm --prefix web ci && npm --prefix web test && npm --prefix web run build   # the page
```

The project is built feature by feature with the pipeline in [factory](factory/README.md). Each feature's spec and review is in [features](features).
