Verdict: FAIL
Fingerprint: b15f3965ac055cfd

## Criteria
- F004-AC1: met. `tests/test_agent.py::test_F004_AC1_every_tool_returns_located_code` compares exact output of the tools, including paths and line numbers. Also checked on seven real repositories (express, mux, zustand, axios, pinia, spring-petclinic, pflag): every line number from `read_file` and `search_code` matched the file, and `find_text` found exactly the lines a brute-force scan found.
- F004-AC2: met. `test_F004_AC2_loop_runs_tools_until_the_answer` goes through the real SDK client and checks that both results of one turn are in one message, in order, and that history only grows. Confirmed with the real command against a local fake server.
- F004-AC3: met. `test_F004_AC3_*` cover `.env`, `..`, absolute paths, secrets in results, and links (skipped where links can't be created). Also refused in my runs: git-ignored files, `secrets.yaml`, `a.py::$DATA`, a folder replaced by a junction, and a file that gained a private key or was deleted after indexing.
- F004-AC4: met. `test_F004_AC4_mistakes_are_reported_back` checks `is_error`, the message, and that the run continues, for each kind of mistake the criterion names.
- F004-AC5: met. `test_F004_AC5_last_round_forces_an_answer` checks `tool_choice` per round and the closing instruction. A fake server that always calls tools was stopped after 30 requests with exit code 1.
- F004-AC6: not met. The tests cover refusal, cut-off, 401/429/500, a lost connection and a computer that was never signed in. A stored sign-in that is expired or incomplete prints a traceback; see Must fix.
- F004-AC7: met. `test_F004_AC7_*` check the shortening and its notice for rows, line ranges, chunks and long lines.

## Must fix
- src/repointel/agent.py:132 (`explain_api_error`): the SDK's credential errors, `CredentialsError` and `WorkloadIdentityError`, are neither `TypeError` nor `APIStatusError`, so they return None and `repointel ask` prints a traceback of over 200 lines instead of a clear message. This affects people who use `ant auth login`, the sign-in the program itself recommends. Reproduced with the real command, a made-up `user_oauth` profile in a temporary `%APPDATA%`, and no `ANTHROPIC_*` variables:
  - Expired sign-in (`expires_at` in the past, token endpoint answers 400 `invalid_grant`): traceback ending in `WorkloadIdentityError: user_oauth refresh failed (HTTP 400)`.
  - Profile present but its credentials file missing: traceback ending in `CredentialsError: Credentials file not found or empty`.
  - `ANTHROPIC_PROFILE=missing`: traceback ending in `CredentialsError: Config file not found`.

  Expected: a short message saying to sign in again, exit code 1, and a test for it. `TokenConnectionError` is both a `WorkloadIdentityError` and an `APIConnectionError`; it should keep the "could not be reached" message.

## Notes
- An error event inside a stream is reported as "returned an error (200): Overloaded", and a rate limit there doesn't get the rate limit message. The text is still understandable.
- A 200 response whose stream ends before its first event gives an `AssertionError` traceback, and tool arguments that aren't valid JSON give a `ValueError` traceback from the SDK. Neither should happen in ordinary use, because the tools are strict.
- A lone surrogate (`"\ud800"`) as `path`, `symbol` or `text` raises `UnicodeEncodeError` in the tools instead of a `ToolError`. Only seen by calling the tools directly.
- After a mid-turn model fallback, calls before the `fallback` block are run and sent back too. The SDK's documentation says some blocks before it must be left out, without saying which; its own tool runner also answers such calls unless resumption is on. Not checkable without the real API; compare with the fallback guide.
- If a file changes during a run, `read_file` shows the new content while the other tools use the index, so line numbers can disagree.
- The largest possible `read_file` result is about 200,000 characters (400 lines of 500). The largest search result seen on the real repositories was about 18,000.
- The real API was not tested: there are no credentials on this computer. Try one real question before relying on the request settings.
