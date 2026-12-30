# F004: Agentic code navigation

## Problem
Real questions ("why does checkout charge twice?") aren't answered by one search. Someone has to search, read, follow a call and look again.

## Behaviour
`repointel ask <path> "<question>"` lets Claude explore the repository with read-only tools until it can answer, then prints the answer. Each step is shown on stderr as it happens. Code excerpts Claude looks at are sent to the Claude API.

## Acceptance criteria
- **F004-AC1** The agent can search code, find exact text, read line ranges, look up definitions and uses of a symbol, see a file's dependencies, and list files. Excerpts always carry their path and line numbers.
- **F004-AC2** The agent keeps going while Claude calls tools, returning all results of one turn together, and stops at Claude's final answer.
- **F004-AC3** The tools reach only indexed files: paths outside the repository, ignored files and secrets are refused, and nothing can be written or run.
- **F004-AC4** A wrong tool call (unknown tool, missing or mistyped argument, unknown file) is reported back to Claude as an error and doesn't end the run.
- **F004-AC5** After a limited number of rounds the agent must answer with what it has, so a run always ends.
- **F004-AC6** Refusals, cut-off answers, missing credentials and API errors end with a clear message and a non-zero exit code.
- **F004-AC7** Large results are shortened, and the text says so, so one call can't fill the context.

## Out of scope
Checking the citations in an answer (F005), changing code, and multi-turn chat.
