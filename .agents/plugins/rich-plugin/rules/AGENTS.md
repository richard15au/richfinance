# RichPlugin — Agent Stack Rules (Antigravity + OmniRoute)

## Shared rules
- Required before any change is finished: run the `typecheck`, `lint`, and `test` commands defined in `.agents/stack.json` (or `.claude/stack.json` if present).
- Never read, print, or send `.env`, API keys, credentials, or real user/student data.
- `vault/specs/` is human-owned: never edit specs, except that the orchestrator may tick checkboxes in a spec's `## Tasks` section.
- Never run destructive data commands (e.g., `prisma migrate reset`, `DROP DATABASE`, force-pushing to `main`).

## Orchestrator workflow
- You plan, delegate, and review. Keep your own reading focused and delegate larger implementation, QA, or documentation subtasks to OmniRoute workers.
- Use the `agent-init` skill once per project to scaffold `.agents/stack.json`, `vault/`, and `.gitignore`.
- Use the `run-spec` skill to implement a spec from `vault/specs/<name>.md`. It applies the `size-rule` skill: small specs are done directly, larger ones are delegated to OmniRoute workers via:
  ```bash
  python3 .agents/plugins/rich-plugin/scripts/omniroute_worker.py --role builder "<task>"
  ```
- Roles:
  - `builder`: feature implementation + unit tests
  - `qa`: integration and E2E tests derived from the spec
  - `docs`: `vault/changelog/` and `vault/architecture/` notes
- The orchestrator alone handles git branches, commits, merges, PRs, and Slack alerts; workers never receive GitHub or Slack credentials.
- Strikes: a worker exit code of `2`, or failing checks on files that worker changed. First strike: rerun once with the exact error. Two strikes on the same file: fix it yourself. Exit code `1`: retry once, then do it yourself and note it in the PR.
- Finish with Conventional Commits on a feature branch (never push directly to `main`), and open a PR linking the spec and changelog note.
