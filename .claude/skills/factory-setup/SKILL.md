---
name: factory-setup
description: Set up the software factory for this project - record what it is, choose the stack and configure the quality gates.
disable-model-invocation: true
argument-hint: "[what you're building]"
---

Prepare this project so features can be built in it. The user's description, if any: $ARGUMENTS

1. **Repository.** Run `git rev-parse --show-toplevel`. If this folder isn't the root of its own repository, tell the user and offer to run `git init -b main` here. Never work in a parent repository. Set `baseBranch` in `factory/config.json` to the real main branch.

2. **Project.** If code exists, learn the stack, commands and conventions from it. If the folder is empty apart from the factory, ask what they're building and for whom, then recommend one stack with a short reason. Ask only what you can't find out.

3. **Skeleton (new projects only).** Once they agree on the stack, create the smallest app that runs and has one real passing test. No features yet.

4. **Gates.** Fill `gates` in `factory/config.json` with `{ "name", "command" }` entries for what the project supports: lint, type check, tests, build. Order them fastest first. Each command must exit by itself, return non-zero on failure and leave tracked files unmodified. There must be a test gate. If existing code already fails a gate, show the user and agree what to do; don't silently drop it.

5. **Facts.** Fill in `factory/PROJECT.md`: what it is, stack, how to run it, conventions, and anything off limits. Keep it under a page.

6. **Verify.** Run `node factory/factory.mjs check`. Then break one test on purpose, confirm the check fails, and restore it.

7. **Commit.** Show `git status`, make sure no secrets or unrelated files are included, and commit the factory and skeleton to the base branch. In an existing project, commit only files you added or changed. Don't push.

Finish by telling the user what the gates cover and suggesting two or three small first features for `/factory-spec`.
