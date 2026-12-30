# F008: Web interface

## Problem
Everything is in the terminal. Long answers, code excerpts and patches are hard to read there, and the commands have to be learned first.

## Behaviour
`repointel ui` starts a web page on this computer and opens it in the browser. The user enters a folder or a GitHub URL, picks a tool, and sees the progress and the result. The page runs the same commands as the terminal, so results and messages are the same.

## Acceptance criteria
- **F008-AC1** `repointel ui` serves the page on 127.0.0.1 only, prints its address and opens the browser. `--port` picks the port and `--no-browser` leaves the browser closed. A port that is in use gives a clear message.
- **F008-AC2** Search, dependencies, references, ask, investigate and fix all work from the page, for folders and GitHub URLs, with the options that matter for each.
- **F008-AC3** Progress appears while a command runs. Stop, or closing the page, ends the command with everything it started, and leaves none of its temporary files behind.
- **F008-AC4** Other websites can't use the server: a request needs the secret from the printed address, and the right host name. Input can't add options to a command. Text from repositories and Claude is shown as text and never run as HTML.
- **F008-AC5** Tools that use Claude say that they send code to the Claude API and cost money, and start only when their button is pressed.
- **F008-AC6** The page can't open pull requests. It runs a repository's code only with a test command that the user typed, next to a warning.
- **F008-AC7** `search`, `deps` and `refs` accept `--json`.
- **F008-AC8** Errors are shown in the page with the command's own message, and a result that came before the error is shown too.
- **F008-AC9** Installing the package is enough to use the page; Node.js is needed only to change it. CI fails if the built page doesn't match its source.

## Out of scope
Use from other computers, accounts, a file browser, and history of earlier results.
