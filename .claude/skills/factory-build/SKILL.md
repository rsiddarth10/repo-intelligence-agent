---
name: factory-build
description: Build an approved feature - tests, implementation, gates and independent review.
disable-model-invocation: true
argument-hint: "<feature ID>"
---

Build feature $ARGUMENTS. By typing this command the user approved its spec, the commits on its feature branch, and use of the `factory-reviewer` subagent.

If no ID was given, run `node factory/factory.mjs status` and ask which one.

1. **Start.** Run `node factory/factory.mjs start <ID>`. If it's already started, switch to its branch and continue from what's there. If it refuses for another reason, fix the cause; don't work around it.
2. **Understand.** Read the spec, `factory/PROJECT.md` and the code involved. Tell the user your approach in a few lines, then continue.
3. **Build, one criterion at a time.** Write a test that includes the criterion's ID in its name (`F001-AC1`, or `F001_AC1` where hyphens aren't allowed). See it fail for the right reason, make it pass, and commit. Follow the project's existing patterns, and stay inside the spec.
4. **Check.** Commit, then run `node factory/factory.mjs check <ID>`. Fix the causes of failures. Never weaken a test, skip one or edit the gates to get a pass.
5. **Review.** Start the `factory-reviewer` subagent with the feature ID, its folder, the base branch and the fingerprint that `check` printed. Give it no summary of your work. It writes `review.md`; never write or edit that file yourself.
6. **Fix.** On FAIL, fix each item, then repeat from step 4. If you think a finding is wrong, show the user the evidence. After three failed reviews, stop and explain what's stuck.
7. **Finish.** Run `node factory/factory.mjs ready <ID>`.

If the spec turns out to be wrong or incomplete, stop and ask. Once the user agrees to a change, edit `spec.md` and run `node factory/factory.mjs approve <ID>`. Never do this without their agreement.

End with what was built, how to try it, anything to check by hand, and that `/factory-ship <ID>` merges it. Don't ship it yourself.
