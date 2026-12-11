---
name: run-spec
description: "Implement a spec from vault/specs/<name>.md using the size rule, OmniRoute workers (with optional parallel worktrees), verification checks, changelog note, and PR."
---

# Run Spec Workflow

Implement `vault/specs/<spec-name>.md`. You are the orchestrator: plan, delegate, and review. Keep your own reading small.

## Steps

0. **Select spec**: If the user didn't name a spec, list `vault/specs/` (skip `_template.md`) and ask which one to implement. If the user explicitly asks to use workers or skip workers, follow that instead of `size-rule`.
1. **Read the spec**: Read `vault/specs/<spec-name>.md`. Open `vault/architecture/` notes only if the spec links them.
2. **Apply `size-rule`**: Load the `size-rule` skill and state in one line whether you will implement directly or delegate to OmniRoute workers, and why.
3. **Create a branch**: Work on `feat/<spec-name>` (never commit or push directly to `main`).
4. **Execute**:
   - **Direct**: Implement the change yourself with unit tests.
   - **Delegate**: Split the spec into coherent subtasks. Write each task in clear English with: goal, target files, acceptance check, and skills to apply (`minimal-code`, `ui-design`, `obsidian-docs`, etc.). Run each worker with:
     ```bash
     python3 .agents/plugins/rich-plugin/scripts/omniroute_worker.py --role builder "<task>"
     ```
     - Use `--role qa` for integration/E2E tests and `--role docs` for vault notes.
     - For long task prompts, write `.agents/logs/task-<n>.md` and pass `@.agents/logs/task-<n>.md`.
     - For independent subtasks touching **different files**, run them in parallel with `--worktree`:
       ```bash
       python3 .agents/plugins/rich-plugin/scripts/omniroute_worker.py --role builder --worktree a "<task a>" &
       python3 .agents/plugins/rich-plugin/scripts/omniroute_worker.py --role builder --worktree b "<task b>" &
       wait
       ```
       Then for each worktree: inspect `git diff HEAD...worker/<name>`, `git merge --squash worker/<name>`, and clean up with `git worktree remove .worktrees/<name> && git branch -D worker/<name>`.
5. **Review & verify**:
   - Inspect `git diff --stat` then `git diff <file>`.
   - Run the project's `typecheck`, `lint`, and `test` commands from `.agents/stack.json`.
6. **Strike rule**:
   - A strike is worker exit code `2`, or checks failing on files that worker changed.
   - **First strike**: rerun once with the exact error in the task prompt.
   - **Two strikes** on the same file: fix it yourself.
   - **Exit code `1`** (API/setup error): retry once, then do it yourself and note it in the PR.
   - After any failed worker, check `git status` and revert half-done files before retrying.
7. **Update spec checkboxes**: Tick completed checkboxes in the spec's `## Tasks` section only. Never modify any other part of the spec.
8. **Write changelog**: Create `vault/changelog/<YYYY-MM-DD>-<spec-name>.md` (delegate with `--role docs` for large changes, or write it yourself for small ones).
9. **Commit & PR**: Commit using Conventional Commits, push `feat/<spec-name>`, and open a PR linking the spec and changelog note.
