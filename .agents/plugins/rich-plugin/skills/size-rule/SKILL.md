---
name: size-rule
description: "Decide whether a coding subtask is done directly by the orchestrator or delegated to an OmniRoute worker. Use before delegating anything, and when planning a spec."
---

# Size rule: direct or delegate?

Delegating has a fixed cost for the orchestrator: reading the spec, writing the worker task, and reviewing the diff. On a very small job that overhead equals writing the code directly.

## Decide per spec, then per subtask
Estimate the total change first (files touched, lines added or changed).

**Do it yourself** when any of these hold:
- the whole spec touches at most 2 files and about 60 changed lines;
- it is a one-line fix, a config change, a rename, or a small doc edit;
- the task text you would write is as long as the code.

**Delegate to OmniRoute** when any of these hold:
- 3 or more files, or about 80+ changed lines in total;
- a test suite or integration/E2E tests to write (`--role qa`);
- independent subtasks that can run in parallel in git worktrees (`--worktree`);
- documentation for a larger change (`--role docs`).

**Never delegate:** security or permission design, data migrations, architecture decisions, or anything touching secrets.

## Rules of thumb
- One worker per coherent subtask, not one per file.
- Thresholds can be customized per project in `.agents/stack.json` (`size_rule`).
- Small spec: write the changelog note yourself in a few lines. Large spec: send it to `--role docs`.
- State in one line which way you chose and why before starting.
