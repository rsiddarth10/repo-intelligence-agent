# F005: Evidence-backed answers

## Problem
A model can cite a file or line that doesn't exist, or that it never looked at. An answer is only worth trusting if its references are checked by something other than the model.

## Behaviour
After Claude answers, the program checks every `path:start-end` citation itself. If some are wrong or there are none, Claude gets one chance to correct the answer. The answer is then printed with the cited code, and anything still unverified is clearly marked.

## Acceptance criteria
- **F005-AC1** A citation counts as verified only if the file is indexed, the lines exist, and Claude was shown all of those lines during this run.
- **F005-AC2** An answer with unverifiable citations, or none, is sent back once with the specific problems. A fully verified answer is not sent back.
- **F005-AC3** The output lists each verified citation once with the cited code read from disk, and lists every citation that is still unverified with the reason.
- **F005-AC4** An answer that still has no citations is marked as having no evidence.
- **F005-AC5** `--json` prints one JSON object with the answer, evidence, problems and token usage, and nothing else on stdout.
- **F005-AC6** Text that only resembles a citation, such as `localhost:8080` or a time, is not treated as one.

## Out of scope
Judging whether the cited lines really support the claim. The output says what was checked.
