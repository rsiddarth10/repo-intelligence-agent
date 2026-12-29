---
name: factory-ship
description: Merge a finished feature into the main branch after re-running the gates on the merged code.
disable-model-invocation: true
argument-hint: "<feature ID>"
---

Ship feature $ARGUMENTS. By typing this command the user approved the local merge, not a push.

1. Run `node factory/factory.mjs status`. If the feature isn't `ready`, say what's missing and stop.
2. Switch to its `feature/...` branch and run `node factory/factory.mjs ship <ID>`. It merges, runs the gates on the result, and undoes the merge if they fail.
3. If it fails, the main branch is unchanged. Explain why and offer to fix it on the feature branch, which then needs a new check, review and `ready`.
4. If it succeeds, say what shipped. If the project has a remote, ask before pushing, and name the remote and branch.
