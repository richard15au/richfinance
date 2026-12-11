#!/usr/bin/env bash
# Scaffold the RichPlugin agent stack in any git project (Antigravity + OmniRoute).
# Only adds what is missing; never overwrites existing files.
# Usage: init.sh [project-dir]
set -euo pipefail

PLUGIN="${PLUGIN_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
T="$PLUGIN/templates"
DIR="${1:-$PWD}"
cd "$DIR"
git rev-parse --show-toplevel >/dev/null 2>&1 || { echo "FAIL not a git repository: $DIR"; exit 1; }
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

copy_if_missing() {
  if [[ -e "$2" ]]; then
    echo "skip    $2 (exists)"
  else
    mkdir -p "$(dirname "$2")"
    cp "$1" "$2"
    echo "created $2"
  fi
}

# Create .agents/stack.json with auto-detected commands if missing
if [[ -e ".agents/stack.json" ]]; then
  echo "skip    .agents/stack.json (exists)"
else
  mkdir -p .agents
  python3 -I - "$ROOT" "$T/stack.json" ".agents/stack.json" <<'PY'
import json, os, sys
root, tmpl, dest = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = json.load(open(tmpl))

pkg = os.path.join(root, "package.json")
pyproject = os.path.join(root, "pyproject.toml")
gomod = os.path.join(root, "go.mod")
cargo = os.path.join(root, "Cargo.toml")

if os.path.exists(pkg):
    try:
        scripts = json.load(open(pkg)).get("scripts") or {}
    except ValueError:
        scripts = {}
    cmds = {}
    if "typecheck" in scripts:
        cmds["typecheck"] = "npm run typecheck"
    elif "check" in scripts:
        cmds["typecheck"] = "npm run check"
    if "lint" in scripts:
        cmds["lint"] = "npm run lint"
    if "test" in scripts:
        cmds["test"] = "npm test"
    if cmds:
        cfg["commands"] = cmds
elif os.path.exists(pyproject):
    cfg["commands"] = {"typecheck": "mypy .", "lint": "ruff check .", "test": "pytest"}
elif os.path.exists(gomod):
    cfg["commands"] = {"typecheck": "go vet ./...", "lint": "go vet ./...", "test": "go test ./..."}
elif os.path.exists(cargo):
    cfg["commands"] = {"typecheck": "cargo check", "lint": "cargo clippy", "test": "cargo test"}

with open(dest, "w") as f:
    json.dump(cfg, f, indent=2)
    f.write("\n")
PY
  echo "created .agents/stack.json (auto-detected commands)"
fi

copy_if_missing "$T/spec-template.md" vault/specs/_template.md
copy_if_missing "$T/goal-template.md" vault/goals/_template.md
mkdir -p vault/changelog vault/architecture

touch .gitignore
if grep -q 'rich-plugin ---' .gitignore; then
  echo "skip    .gitignore (block already present)"
else
  { echo; cat "$T/gitignore.add"; } >> .gitignore
  echo "updated .gitignore"
fi

GLOBAL_ENV="$HOME/.config/rich-plugin/env"
if [[ ! -f "$GLOBAL_ENV" ]]; then
  echo "note    global OmniRoute config not found at $GLOBAL_ENV"
  echo "        copy $T/env.example to $GLOBAL_ENV and set OMNIROUTE_BASE_URL, OMNIROUTE_API_KEY, OMNIROUTE_MODEL"
else
  echo "ok      global OmniRoute config present ($GLOBAL_ENV)"
fi

echo "done"
