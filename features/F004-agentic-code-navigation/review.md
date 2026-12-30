Verdict: FAIL
Fingerprint: caaeba28b65b422d

The program behaves as the spec asks in everything I ran, and the sign-in problem from round 1 is fixed. The verdict is FAIL only because one part of AC3, refusing ignored files, has no test that would notice it breaking.

## Criteria
- F004-AC1: met. `tests/test_agent.py::test_F004_AC1_every_tool_returns_located_code` compares tool output with paths and line numbers; it fails when the line numbers are shifted by one.
- F004-AC2: met. `test_F004_AC2_loop_runs_tools_until_the_answer` checks the requests the real SDK client sends: both results in one message, and history that only grows. `test_F004_AC2_calls_of_a_model_that_was_replaced_are_dropped` fails when the filter is removed or when it also drops the text and the `fallback` block.
- F004-AC3: behaviour met, partly untested. `test_F004_AC3_*` cover `.env`, `..`, absolute paths and secrets in results; the link test is skipped where links can't be created. No test covers ignored files, which the criterion names; see Must fix.
- F004-AC4: met. `test_F004_AC4_mistakes_are_reported_back` fails in all seven cases when `is_error` is removed.
- F004-AC5: met. `test_F004_AC5_last_round_forces_an_answer` fails when the last round still allows tools. With the real command and a fake server that always calls tools, the run stopped after 30 requests with exit code 1.
- F004-AC6: met. The tests cover refusal, cut-off, 401/429/500, missing credentials, a lost connection and unusable sign-ins; the two new sign-in tests fail when the new handling is removed.
- F004-AC7: met. `test_F004_AC7_*` fail when the notice for rows or for line ranges is removed.

## Must fix
- tests/test_agent.py (AC3; a missing test, not a defect in the program): nothing checks that `read_file` refuses an ignored file. I removed the `self.graph.has_file(path)` check in `CodeTools.file_lines` (src/repointel/tools.py) in a temporary copy. `read_file` then returned the content of a git-ignored `local_notes.py`, and all 316 non-live tests still passed. With the shipped code the same call is refused. Add a test that puts a file and a `.gitignore` naming it in a git repository, updates the index, and expects `read_file` to raise "not an indexed file". I tried such a test: it passes on the shipped code and fails on the changed copy.

## Notes
- Round 1's must-fix item is confirmed fixed. Its script now gives a one-line message and exit code 1 for an expired sign-in and for a missing credentials file. So do a missing profile, credentials that aren't valid JSON or aren't an object, and an unknown sign-in type. Being offline during a refresh keeps the "could not be reached" message.
- A default profile file that isn't valid JSON is reported as "needs credentials" rather than as unreadable. The advice still works.
- What is sent back after a fallback matches the rule described in the review request, also with two fallbacks in one turn. A tool call cut off by the fallback doesn't crash the run.
- If a turn stops for tool use but its only calls come before the last `fallback` block, the next user message has empty content (`"content": []`), which the API may reject. I found no sign that the API produces such a turn.
- The SDK's documentation for resumed turns says a replacement model may start its text again, so an answer could repeat text from before a fallback.
- Not changed since round 1 and still true: a stream that ends before its first event gives a traceback; a lone surrogate in a tool argument isn't reported as a tool error; `read_file` reads the current file while the other tools use the index.
- The real API was not tested, because there are no credentials on this computer. Try one real question before relying on the request settings.
