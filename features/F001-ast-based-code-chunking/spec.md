# F001: AST-based code chunking

## Problem
Splitting code every N characters cuts functions in half, so search returns fragments nobody can use. Chunks should follow the code's own structure and know exactly which lines they came from.

## Behaviour
`repointel chunks <path>` lists the chunks for a repository: location, kind and symbol name. Functions, methods and classes become chunks named after the symbol. Files in other text formats are split into line windows. Files that shouldn't be indexed are left out.

## Acceptance criteria
- **F001-AC1** For Python, JavaScript, TypeScript, Go and Java, every named function, method and class (including interface methods and other declarations without a body) is reported as a symbol with its qualified name (such as `Cart.total`), kind, and exact first and last line, including decorators and the comment directly above it at the same indent.
- **F001-AC2** A function that fits the size limit is never split across chunks. A longer one is split at line boundaries, and every part keeps the symbol's name.
- **F001-AC3** Chunks of a file never overlap, and together they cover every non-blank line.
- **F001-AC4** A file with syntax errors, or in a language without a parser, still produces chunks and never raises.
- **F001-AC5** Files ignored by git, binary files, files over the size limit, minified files (very long lines), generated lock files, symbolic links, and likely secrets (such as `.env` and private keys) never end up in chunks. If git can't list the files of a git repository, the command stops instead of guessing which are ignored.
- **F001-AC6** `repointel chunks <path>` prints `path:start-end kind name` per chunk, and exits non-zero with a clear message when the path is not a folder.

## Out of scope
Storing chunks, searching, and languages beyond the five listed.
