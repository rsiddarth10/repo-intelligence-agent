Verdict: PASS
Fingerprint: 6fd8cd315163b1e2

The missing test from round 2 is in place and does its job. Only `tests/test_agent.py` changed in `src` and `tests` since then. Lint, format, types and all 317 non-live tests pass, none skipped. "Fails when" below means I broke the code that way in a temporary copy and ran `tests/test_agent.py`.

## Criteria
- F004-AC1: met. `tests/test_agent.py::test_F004_AC1_every_tool_returns_located_code` compares the output of all six tools; in round 2 it failed when line numbers were shifted by one.
- F004-AC2: met. `test_F004_AC2_loop_runs_tools_until_the_answer` fails when the results of one turn are sent in separate messages. `test_F004_AC2_calls_of_a_model_that_was_replaced_are_dropped` covers a model fallback in the middle of a turn (checked in round 2).
- F004-AC3: met. `test_F004_AC3_ignored_file_is_refused` is new and fails when the indexed-files check in `CodeTools.file_lines` is removed, which no test noticed before. `test_F004_AC3_only_indexed_files_can_be_read` covers `.env`, `..`, absolute and unknown paths, and fails when the check in `file_dependencies` is removed. Other tests cover secrets in results and links. "Nothing can be written or run" follows from the tool list: all six tools only read, `test_F004_AC1_tool_schemas_are_strict_and_match_the_functions` ties the list to the functions, and a call to an unlisted tool is refused.
- F004-AC4: met. `test_F004_AC4_mistakes_are_reported_back` fails when the check for unknown tools, missing arguments or argument types is removed. An unknown file raises the same `ToolError`, checked in the AC3 tests, and the loop reports every `ToolError` the same way.
- F004-AC5: met. `test_F004_AC5_last_round_forces_an_answer` failed in round 2 when the last round still allowed tools.
- F004-AC6: met. Tests fail when the handling of early stops (refusal, cut-off), missing credentials, 401, 429, other API errors or lost connections is removed; round 2 showed the same for unusable sign-ins.
- F004-AC7: met. `test_F004_AC7_*` fail when the limit on rows, file lines or line length is removed, or the notice on a shortened search excerpt.

## Must fix
None.

## Notes
- If a turn stops for tool use but its only calls come before the last `fallback` block, the next user message has empty content (`"content": []`), which the API may reject. I found no sign that the API produces such a turn.
- The SDK's documentation for resumed turns says a replacement model may start its text again, so an answer could repeat text from before a fallback.
- Known since round 1: a stream that ends before its first event gives a traceback; a lone surrogate in a tool argument isn't reported as a tool error; `read_file` reads the current file while the other tools use the index.
- The real API was not tested, because there are no credentials on this computer. Try one real question before relying on the request settings.
