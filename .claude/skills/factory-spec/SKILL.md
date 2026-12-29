---
name: factory-spec
description: Turn an idea into a feature spec with testable acceptance criteria. Use when the user wants to plan a new feature in the factory.
argument-hint: "<feature idea>"
---

Write a spec for: $ARGUMENTS

1. Read `factory/PROJECT.md` and the code this feature touches. If there are no gates in `factory/config.json`, tell the user to run `/factory-setup` first and stop.
2. If the idea is really several features, propose the split and spec only the first. A good size is one reviewable change with about three to seven criteria.
3. Ask about decisions that change what gets built and that the code can't answer. Pick sensible defaults for the rest and state them in the spec.
4. Run `node factory/factory.mjs new "<short title>"` and fill in the `spec.md` it creates. Replace every `[FILL IN]`.
   - Each criterion is one line starting `- **F001-AC1**` with the feature's own ID, and describes something observable: given this, when that, then this.
   - Include the failure cases a user would hit, not only the success path.
   - Describe behaviour, not implementation.
5. Show the user the criteria, the defaults you chose and what's out of scope. Ask for changes.

Don't write any code. Building starts when the user types `/factory-build <ID>`, which is their approval of the spec.
