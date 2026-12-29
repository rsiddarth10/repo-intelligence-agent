# Software factory

Builds a project one feature at a time with Claude Code. You decide what gets built and what gets merged. Claude does the work in between, and a script checks it.

## Use it

Open this folder in Claude Code, then:

| Step | You type | What happens |
| --- | --- | --- |
| Once | `/factory-setup <what you're building>` | Picks the stack, creates a small working app and sets up the gates (lint, tests, build) |
| 1 | `/factory-spec <idea>` | Writes a spec with testable acceptance criteria for you to edit |
| 2 | `/factory-build F001` | Approves the spec. Builds on a branch, runs the gates, gets an independent review |
| 3 | `/factory-ship F001` | Merges into main if the gates still pass on the merged code. Doesn't push |

Repeat 1 to 3 for each feature. To see where everything stands: `node factory/factory.mjs status`

## Use it in an existing project

```
node factory/factory.mjs install "C:\path\to\project"
```

Existing files are kept. Then open that project in Claude Code and run `/factory-setup`. The project must be the root of its own git repository.

## What the script enforces

A feature can't be marked ready or shipped unless:

- the gates passed on exactly the code being shipped
- every acceptance criterion's ID appears in the code, normally in a test, or it is marked `(manual)`
- the reviewer passed that same code
- the spec hasn't changed since it was approved

These rules catch skipped steps. They aren't a security boundary: Claude can edit files in the project, including these. Whether a test is meaningful is the reviewer's judgement, so look at the change yourself before shipping anything important.

## Files

- `factory/config.json`: main branch and gate commands
- `factory/PROJECT.md`: project facts Claude reads before each feature
- `factory/spec-template.md`: starting point for specs
- `features/F001-.../`: spec, status and review for each feature
- `.claude/`: the four commands and the reviewer

After changing `factory/factory.mjs`, run `node --test factory/factory.test.mjs`.
