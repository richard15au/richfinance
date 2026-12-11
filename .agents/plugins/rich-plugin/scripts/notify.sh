#!/usr/bin/env bash
# Optional Slack alert for Antigravity Stop hook.
# Reads SLACK_WEBHOOK_URL and SLACK_NOTIFY_ON_STOP from:
#   1) environment
#   2) project .env (using cwd from hook stdin)
#   3) ~/.config/rich-plugin/env
# Silent no-op unless SLACK_WEBHOOK_URL is set and SLACK_NOTIFY_ON_STOP=1.
# Always outputs valid JSON ({}) to stdout as required by Antigravity hooks.
set -uo pipefail

INPUT="$(cat || true)"

# Never run inside OmniRoute worker subprocesses
if [[ "${OMNIROUTE_WORKER:-}" == "1" ]]; then
  echo "{}"
  exit 0
fi

python3 -I - "$INPUT" <<'PY' || true
import json, os, sys, urllib.request

def read_env_file(path, key):
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                if k.strip() == key:
                    return v.strip().strip('"').strip("'")
    except OSError:
        return ""
    return ""

try:
    data = json.loads(sys.argv[1] or "{}")
except ValueError:
    data = {}

cwd = data.get("cwd") or (data.get("workspacePaths") or [""])[0] or os.getcwd()
proj_env = os.path.join(cwd, ".env") if cwd else ""
global_env = os.path.expanduser("~/.config/rich-plugin/env")

def get_cfg(key):
    return os.environ.get(key) or read_env_file(proj_env, key) or read_env_file(global_env, key)

url = get_cfg("SLACK_WEBHOOK_URL")
stop_flag = get_cfg("SLACK_NOTIFY_ON_STOP")

if url and stop_flag == "1":
    project = os.path.basename(cwd.rstrip("/")) or "antigravity"
    reason = data.get("terminationReason") or "done"
    text = f":white_check_mark: *{project}*: Antigravity finished a turn ({reason})"
    payload = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=8).read()
    except Exception:
        pass
PY

echo "{}"
exit 0
