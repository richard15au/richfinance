#!/usr/bin/env python3
"""OmniRoute tool-calling worker for Antigravity (RichPlugin).

Runs ONE subtask against an OmniRoute OpenAI-compatible /chat/completions endpoint
using safe, sandboxed tools (read_file, edit_file, write_file, list_files,
grep_files, run_command, load_skill) and optional git worktree isolation.

Zero third-party dependencies (Python 3 standard library only).

Usage:
  omniroute_worker.py [--role builder|qa|docs] [--worktree NAME] [--max-turns N]
                      [--model MODEL] [--base-url URL] [--skill s1,s2] "task text"
  omniroute_worker.py --dry-run-config

Config resolution order:
  1. CLI flags (--model, --fallback-models, --base-url)
  2. Environment variables (OMNIROUTE_BASE_URL, OMNIROUTE_API_KEY, OMNIROUTE_MODEL, OMNIROUTE_FALLBACK_MODELS)
  3. Project .env (parsed safely, never sourced)
  4. Project .agents/stack.json (or .claude/stack.json) for model/fallback_models/base_url/commands
  5. Global ~/.config/rich-plugin/env

Exit codes:
  0 = OK (valid SUMMARY line)
  1 = setup / config / API error
  2 = worker failed, BLOCKED, max turns reached, or missing SUMMARY (strike)
"""

import argparse
import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

PLUGIN_ROOT = Path(os.environ.get("PLUGIN_ROOT") or Path(__file__).resolve().parent.parent).resolve()
GLOBAL_ENV_PATH = Path.home() / ".config/rich-plugin/env"
MAX_FILE_BYTES = 200_000
MAX_CMD_OUTPUT = 16_000

SECRET_RE = re.compile(
    r"(^|/)(\.env(\.[^/]*)?|[^/]*\.(pem|key|p12|pfx|crt)|id_(rsa|ed25519|ecdsa)[^/]*"
    r"|secrets?(/|$|\.)|credentials[^/]*|\.npmrc|\.pgpass)$|(^|/)\.git(/|$)",
    re.I,
)

WRITE_DENY_RE = re.compile(
    r"(^|/)(vault/specs/|\.agents/|\.claude/|node_modules/|(CLAUDE|AGENTS|GEMINI)\.md$)",
    re.I,
)

STRIP_ENV_KEYS = {
    "OMNIROUTE_API_KEY",
    "DEEPSEEK_API_KEY",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "OPENAI_API_KEY",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "SLACK_WEBHOOK_URL",
    "SLACK_BOT_TOKEN",
}

FORBIDDEN_CMD_PREFIXES = (
    "rm ",
    "rm",
    "git push",
    "git commit",
    "git reset",
    "git checkout",
    "git clean",
    "npx prisma migrate",
    "prisma migrate",
)


def die(code: int, msg: str) -> None:
    print(f"FAIL {msg}")
    sys.exit(code)


def read_env_file(path: Path, key: str) -> str:
    if not path.is_file():
        return ""
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            if k.strip() == key:
                return v.strip().strip('"').strip("'")
    except OSError:
        return ""
    return ""


def get_git_root() -> Path:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return Path(out).resolve()
    except Exception:
        die(1, "not inside a git repository")


def load_stack_config(root: Path) -> dict:
    for rel in (".agents/stack.json", ".claude/stack.json"):
        p = root / rel
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                die(1, f"invalid JSON in {rel}")
    return {}


def resolve_setting(key: str, cli_val: str, proj_env: Path, stack_val: str, default: str = "") -> str:
    return (
        cli_val
        or os.environ.get(key, "")
        or read_env_file(proj_env, key)
        or stack_val
        or read_env_file(GLOBAL_ENV_PATH, key)
        or default
    )


def parse_model_list(raw: str | list | None) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(m).strip() for m in raw if str(m).strip()]
    return [m.strip() for m in str(raw).split(",") if m.strip()]


def resolve_fallback_models(cli_val: str, proj_env: Path, stack: dict) -> list[str]:
    if cli_val:
        return parse_model_list(cli_val)
    if os.environ.get("OMNIROUTE_FALLBACK_MODELS"):
        return parse_model_list(os.environ["OMNIROUTE_FALLBACK_MODELS"])
    proj_val = read_env_file(proj_env, "OMNIROUTE_FALLBACK_MODELS")
    if proj_val:
        return parse_model_list(proj_val)
    if stack.get("fallback_models"):
        return parse_model_list(stack["fallback_models"])
    return parse_model_list(read_env_file(GLOBAL_ENV_PATH, "OMNIROUTE_FALLBACK_MODELS"))


def build_allowed_commands(stack: dict) -> list[str]:
    cmds = stack.get("commands") or {
        "typecheck": "npm run typecheck",
        "lint": "npm run lint",
        "test": "npm test",
    }
    allowed = ["git status", "git diff", "ls"]
    for c in list(cmds.values()) + list(stack.get("extra_allowed") or []):
        if isinstance(c, str) and c.strip():
            allowed.append(c.strip())
    return allowed


def command_is_allowed(cmd: str, allowed_prefixes: list[str]) -> tuple[bool, str]:
    c = cmd.strip()
    if not c:
        return False, "empty command"
    # Disallow shell metacharacters since we run without a shell
    if any(tok in c for tok in ("&&", "||", ";", "|", "`", "$(", ">", "<", "\n")):
        return False, "shell operators/pipes/redirections are not allowed"
    for bad in FORBIDDEN_CMD_PREFIXES:
        if c == bad or c.startswith(bad + " "):
            return False, f"forbidden command: {bad}"
    for prefix in allowed_prefixes:
        if c == prefix or c.startswith(prefix + " "):
            return True, ""
    return False, f"command not in allowlist ({', '.join(allowed_prefixes)})"


class Sandbox:
    def __init__(self, workdir: Path, repo_root: Path, allowed_cmds: list[str]):
        self.workdir = workdir.resolve()
        self.repo_root = repo_root.resolve()
        self.allowed_cmds = allowed_cmds

    def _resolve(self, rel_path: str, for_write: bool = False) -> tuple[Path, str]:
        if not rel_path or rel_path.startswith("/") or ".." in Path(rel_path).parts:
            raise ValueError(f"invalid relative path: {rel_path}")
        target = (self.workdir / rel_path).resolve()
        if self.workdir not in target.parents and target != self.workdir:
            raise ValueError(f"path escapes workspace: {rel_path}")
        rel = target.relative_to(self.workdir).as_posix()
        if SECRET_RE.search(rel):
            raise ValueError(f"access denied for secret path: {rel}")
        if for_write and WRITE_DENY_RE.search(rel):
            raise ValueError(f"write denied for protected path: {rel}")
        return target, rel

    def read_file(self, path: str, start_line: int | None = None, end_line: int | None = None) -> str:
        target, rel = self._resolve(path, for_write=False)
        if not target.is_file():
            return f"ERROR: file not found: {rel}"
        if target.stat().st_size > MAX_FILE_BYTES:
            return f"ERROR: file too large (>{MAX_FILE_BYTES} bytes): {rel}"
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, start_line or 1)
        e = min(len(lines), end_line or len(lines))
        numbered = [f"{i}: {lines[i - 1]}" for i in range(s, e + 1)]
        return f"--- {rel} (lines {s}-{e} of {len(lines)}) ---\n" + "\n".join(numbered)

    def write_file(self, path: str, content: str) -> str:
        target, rel = self._resolve(path, for_write=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"OK: wrote {rel} ({len(content)} bytes)"

    def edit_file(self, path: str, old_text: str, new_text: str) -> str:
        target, rel = self._resolve(path, for_write=True)
        if not target.is_file():
            return f"ERROR: file not found: {rel}"
        text = target.read_text(encoding="utf-8")
        count = text.count(old_text)
        if count == 0:
            return f"ERROR: old_text not found in {rel}"
        if count > 1:
            return f"ERROR: old_text matched {count} times in {rel}; include more context"
        target.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
        return f"OK: edited {rel}"

    def list_files(self, pattern: str = "**/*") -> str:
        results = []
        skip_dirs = {".git", "node_modules", ".worktrees", ".venv", "__pycache__", "dist", "build"}
        for dirpath, dirnames, filenames in os.walk(self.workdir):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                full = Path(dirpath) / fn
                rel = full.relative_to(self.workdir).as_posix()
                if SECRET_RE.search(rel):
                    continue
                if pattern in ("*", "**/*", "") or fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(fn, pattern):
                    results.append(rel)
                    if len(results) >= 200:
                        return "\n".join(sorted(results)) + "\n...(truncated at 200 files)"
        return "\n".join(sorted(results)) or "(no matching files)"

    def grep_files(self, query: str, glob_pattern: str = "*") -> str:
        try:
            rx = re.compile(query)
        except re.error as e:
            return f"ERROR: invalid regex: {e}"
        matches = []
        skip_dirs = {".git", "node_modules", ".worktrees", ".venv", "__pycache__", "dist", "build"}
        for dirpath, dirnames, filenames in os.walk(self.workdir):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                full = Path(dirpath) / fn
                rel = full.relative_to(self.workdir).as_posix()
                if SECRET_RE.search(rel):
                    continue
                if glob_pattern not in ("*", "**/*", "") and not (
                    fnmatch.fnmatch(rel, glob_pattern) or fnmatch.fnmatch(fn, glob_pattern)
                ):
                    continue
                try:
                    if full.stat().st_size > MAX_FILE_BYTES:
                        continue
                    for idx, line in enumerate(full.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                        if rx.search(line):
                            matches.append(f"{rel}:{idx}: {line[:200]}")
                            if len(matches) >= 100:
                                return "\n".join(matches) + "\n...(truncated at 100 matches)"
                except OSError:
                    continue
        return "\n".join(matches) or "(no matches)"

    def run_command(self, command: str) -> str:
        ok, reason = command_is_allowed(command, self.allowed_cmds)
        if not ok:
            return f"ERROR: {reason}"
        try:
            argv = shlex.split(command)
        except ValueError as e:
            return f"ERROR: invalid command syntax: {e}"
        env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV_KEYS}
        env["OMNIROUTE_WORKER"] = "1"
        try:
            proc = subprocess.run(
                argv,
                cwd=self.workdir,
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
                shell=False,
            )
            out = (proc.stdout + "\n" + proc.stderr).strip()
            if len(out) > MAX_CMD_OUTPUT:
                out = out[:MAX_CMD_OUTPUT] + "\n...(output truncated)"
            return f"EXIT {proc.returncode}\n{out}"
        except subprocess.TimeoutExpired:
            return "ERROR: command timed out after 180s"
        except FileNotFoundError:
            return f"ERROR: executable not found: {argv[0]}"

    def load_skill(self, name: str) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            return f"ERROR: invalid skill name: {name}"
        candidates = [
            self.workdir / ".agents/skills" / name / "SKILL.md",
            self.workdir / ".claude/skills" / name / "SKILL.md",
            PLUGIN_ROOT / "skills" / name / "SKILL.md",
        ]
        for p in candidates:
            if p.is_file():
                return p.read_text(encoding="utf-8")
        return f"ERROR: skill not found: {name}"


TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file inside the repository (with line numbers).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path from repo root."},
                    "start_line": {"type": "integer", "description": "Optional 1-based start line."},
                    "end_line": {"type": "integer", "description": "Optional 1-based end line."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact unique substring in an existing file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string", "description": "Exact text to replace (must match once)."},
                    "new_text": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside the repository.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in the repository matching an optional glob pattern.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern like '*.ts' or 'src/**/*'."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_files",
            "description": "Search for a regex pattern across repository files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Regex pattern to search for."},
                    "glob_pattern": {"type": "string", "description": "Optional filename glob filter."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run an allow-listed verification or inspection command (e.g. typecheck, lint, test, git status, git diff).",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": "Load a skill's instructions (e.g. minimal-code, ui-design, obsidian-docs, stack-rules).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
]


# Providers known to ignore OpenAI `tools` (use prompt-based tool calls instead).
TEXT_TOOL_PREFIXES = ("ddgw/", "auto/fast")

TEXT_TOOL_INSTRUCTIONS = """
## Output protocol (chat-only backup mode)
The runner has already read and attached the relevant repository files below.
- If the task requires editing or creating files, return SEARCH/REPLACE blocks in this exact format:

path/relative/to/repo
<<<<<<< SEARCH
exact existing lines
=======
replacement lines
>>>>>>> REPLACE

(Leave SEARCH empty to create a new file.)
- If the task is read-only / analysis only, do not output SEARCH/REPLACE blocks.
- Your VERY LAST LINE must be:
SUMMARY: <what you found or changed, one sentence>; checks: <none or checks noted>
""".strip()

SEARCH_REPLACE_RE = re.compile(
    r"(?m)^([^\s`<>][^\n]*?)\n<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)\n>>>>>>> REPLACE",
    re.S,
)
FILE_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)(?![A-Za-z0-9_./-])")


def preload_mentioned_files(sb: Sandbox, task_text: str) -> str:
    seen: list[str] = []
    sections: list[str] = []
    for match in FILE_TOKEN_RE.finditer(task_text):
        cand = match.group(1).rstrip(".,:;)")
        if cand in seen:
            continue
        try:
            target, rel = sb._resolve(cand, for_write=False)
        except ValueError:
            continue
        if target.is_file():
            seen.append(cand)
            sections.append(sb.read_file(rel))
            if len(sections) >= 8:
                break
    return "\n\n".join(sections)


def apply_search_replace_blocks(sb: Sandbox, content: str) -> list[str]:
    notes: list[str] = []
    for path_raw, old_text, new_text in SEARCH_REPLACE_RE.findall(content or ""):
        rel = path_raw.strip().strip("`")
        if not old_text.strip():
            notes.append(sb.write_file(rel, new_text))
        else:
            notes.append(sb.edit_file(rel, old_text, new_text))
    return notes


def uses_text_tools(model: str) -> bool:
    return model.startswith(TEXT_TOOL_PREFIXES)


def call_omniroute(
    base_url: str,
    api_key: str,
    models: list[str],
    messages: list[dict],
    preloaded_files: str = "",
) -> tuple[dict, str, bool]:
    url = base_url.rstrip("/") + "/chat/completions"
    errors: list[str] = []

    for idx, model in enumerate(models):
        text_mode = uses_text_tools(model)
        req_messages = messages
        payload: dict = {
            "model": model,
            "temperature": 0,
        }
        if text_mode:
            # Chat-only proxies (e.g. ddgw) ignore `system` and `tools`, so fold instructions + preloaded
            # files into the first `user` message.
            sys_parts = []
            req_messages = []
            for m in messages:
                role = m.get("role", "user")
                if role == "system":
                    sys_parts.append((m.get("content") or "") + "\n\n" + TEXT_TOOL_INSTRUCTIONS)
                elif role == "tool":
                    req_messages.append({"role": "user", "content": f"Tool result:\n{m.get('content', '')}"})
                else:
                    req_messages.append({"role": role, "content": m.get("content") or ""})
            if req_messages:
                blocks = []
                if sys_parts:
                    blocks.append("\n\n".join(sys_parts))
                if preloaded_files:
                    blocks.append("## Preloaded repository files\n" + preloaded_files)
                blocks.append("## Task\n" + req_messages[0]["content"])
                req_messages[0] = {"role": "user", "content": "\n\n---\n\n".join(blocks)}
            payload["messages"] = req_messages
        else:
            payload["messages"] = req_messages
            payload["tools"] = TOOLS_SCHEMA
            payload["tool_choice"] = "auto"

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        retries = 2 if idx < len(models) - 1 else 3
        for attempt in range(retries):
            try:
                with urllib.request.urlopen(req, timeout=300) as resp:
                    return json.loads(resp.read().decode("utf-8")), model, text_mode
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", errors="replace")[:400]
                if e.code == 401 and idx == len(models) - 1:
                    die(1, f"OmniRoute auth error HTTP {e.code}: {detail}")
                if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                    time.sleep(2 ** (attempt + 1))
                    continue
                errors.append(f"{model} -> HTTP {e.code}: {detail}")
                break
            except Exception as e:
                if attempt < retries - 1:
                    time.sleep(2 ** (attempt + 1))
                    continue
                errors.append(f"{model} -> {e}")
                break

    die(1, "OmniRoute API failed across all models: " + " | ".join(errors))


def dispatch_tool(sb: Sandbox, name: str, args: dict) -> str:
    try:
        if name == "read_file":
            return sb.read_file(args["path"], args.get("start_line"), args.get("end_line"))
        if name == "edit_file":
            return sb.edit_file(args["path"], args["old_text"], args["new_text"])
        if name == "write_file":
            return sb.write_file(args["path"], args["content"])
        if name == "list_files":
            return sb.list_files(args.get("pattern", "**/*"))
        if name == "grep_files":
            return sb.grep_files(args["query"], args.get("glob_pattern", "*"))
        if name == "run_command":
            return sb.run_command(args["command"])
        if name == "load_skill":
            return sb.load_skill(args["name"])
        return f"ERROR: unknown tool: {name}"
    except Exception as e:
        return f"ERROR: {e}"


def main() -> None:
    ap = argparse.ArgumentParser(description="Run a sandboxed OmniRoute worker subtask.")
    ap.add_argument("--role", default="builder", choices=("builder", "qa", "docs"))
    ap.add_argument("--worktree", default="", help="Run in .worktrees/NAME on branch worker/NAME")
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--model", default="")
    ap.add_argument("--fallback-models", default="", help="Comma-separated backup models")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--skill", default="", help="Comma-separated skills to preload")
    ap.add_argument("--dry-run-config", action="store_true", help="Print resolved config and exit")
    ap.add_argument("task", nargs="?", default="", help="Task text or @path/to/task.md")
    args = ap.parse_args()

    repo_root = get_git_root()
    proj_env = repo_root / ".env"
    stack = load_stack_config(repo_root)

    base_url = resolve_setting("OMNIROUTE_BASE_URL", args.base_url, proj_env, stack.get("base_url", ""))
    api_key = resolve_setting("OMNIROUTE_API_KEY", "", proj_env, "")
    model = resolve_setting("OMNIROUTE_MODEL", args.model, proj_env, stack.get("model", ""))
    fallback_models = [m for m in resolve_fallback_models(args.fallback_models, proj_env, stack) if m != model]
    model_chain = ([model] if model else []) + fallback_models
    allowed_cmds = build_allowed_commands(stack)

    if args.dry_run_config:
        masked = (api_key[:4] + "..." + api_key[-4:]) if len(api_key) >= 10 else ("(set)" if api_key else "(missing)")
        print(
            json.dumps(
                {
                    "plugin_root": str(PLUGIN_ROOT),
                    "repo_root": str(repo_root),
                    "global_env": str(GLOBAL_ENV_PATH),
                    "global_env_exists": GLOBAL_ENV_PATH.is_file(),
                    "base_url": base_url or "(missing)",
                    "api_key": masked,
                    "model": model or "(missing)",
                    "fallback_models": fallback_models,
                    "role": args.role,
                    "allowed_commands": allowed_cmds,
                },
                indent=2,
            )
        )
        sys.exit(0)

    if not args.task:
        die(1, "missing task argument (pass task string or @path/to/task.md)")
    if not base_url:
        die(1, f"OMNIROUTE_BASE_URL not set (configure {GLOBAL_ENV_PATH} or .env)")
    if not api_key:
        die(1, f"OMNIROUTE_API_KEY not set (configure {GLOBAL_ENV_PATH} or .env)")
    if not model:
        die(1, f"OMNIROUTE_MODEL not set (configure {GLOBAL_ENV_PATH} or .env)")

    task_text = args.task
    if task_text.startswith("@"):
        p = repo_root / task_text[1:]
        if not p.is_file():
            die(1, f"task file not found: {task_text[1:]}")
        task_text = p.read_text(encoding="utf-8")

    role_core = PLUGIN_ROOT / "roles/core.md"
    role_file = PLUGIN_ROOT / "roles" / f"{args.role}.md"
    if not role_core.is_file() or not role_file.is_file():
        die(1, f"missing role prompt files in {PLUGIN_ROOT / 'roles'}")

    workdir = repo_root
    wt_symlinks: list[str] = []
    if args.worktree:
        workdir = repo_root / ".worktrees" / args.worktree
        try:
            subprocess.run(
                ["git", "-C", str(repo_root), "worktree", "add", "-q", "-b", f"worker/{args.worktree}", str(workdir), "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as e:
            die(1, f"failed to create worktree {args.worktree}: {e.stderr.strip()}")
        for dep in ("node_modules", ".venv"):
            src = repo_root / dep
            dst = workdir / dep
            if src.exists() and not dst.exists():
                dst.symlink_to(src)
                wt_symlinks.append(dep)

    sb = Sandbox(workdir, repo_root, allowed_cmds)

    system_parts = [
        role_core.read_text(encoding="utf-8"),
        role_file.read_text(encoding="utf-8"),
        f"## Allowed commands\n" + "\n".join(f"- `{c}`" for c in allowed_cmds),
    ]
    extra_prompt = repo_root / ".agents/worker/extra.md"
    if extra_prompt.is_file():
        system_parts.append(extra_prompt.read_text(encoding="utf-8"))
    if args.skill:
        for sname in [s.strip() for s in args.skill.split(",") if s.strip()]:
            system_parts.append(f"## Skill: {sname}\n" + sb.load_skill(sname))

    messages: list[dict] = [
        {"role": "system", "content": "\n\n".join(system_parts)},
        {"role": "user", "content": task_text},
    ]

    total_in = 0
    total_out = 0
    final_text = ""
    turns = 0
    hit_max_turns = True
    models_used: list[str] = []

    preloaded_files = preload_mentioned_files(sb, task_text)

    for turn in range(1, args.max_turns + 1):
        turns = turn
        resp, used_model, text_mode = call_omniroute(
            base_url, api_key, model_chain, messages, preloaded_files=preloaded_files
        )
        if used_model not in models_used:
            models_used.append(used_model)
        usage = resp.get("usage") or {}
        total_in += int(usage.get("prompt_tokens") or 0)
        total_out += int(usage.get("completion_tokens") or 0)

        choices = resp.get("choices") or []
        if not choices:
            die(1, "OmniRoute returned empty choices")
        msg = choices[0].get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        content = msg.get("content") or ""

        messages.append(msg)

        if tool_calls:
            for tc in tool_calls:
                fn = tc.get("function") or {}
                fname = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    fargs = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except ValueError:
                    fargs = {}
                result = dispatch_tool(sb, fname, fargs)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": result,
                    }
                )
            continue

        if text_mode:
            applied = apply_search_replace_blocks(sb, content)
            if applied:
                messages.append({"role": "user", "content": "Applied edits:\n" + "\n".join(applied)})

        final_text = content
        hit_max_turns = False
        break

    log_dir = repo_root / ".agents/logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"worker-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{args.worktree or 'main'}-{os.getpid()}.json"
    log_path.write_text(
        json.dumps(
            {
                "model": model,
                "fallback_models": fallback_models,
                "models_used": models_used,
                "role": args.role,
                "worktree": args.worktree,
                "turns": turns,
                "tokens": {"in": total_in, "out": total_out},
                "hit_max_turns": hit_max_turns,
                "final_text": final_text,
                "messages": messages,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    lines = final_text.strip().splitlines()
    summary = next((l for l in reversed(lines) if l.startswith("SUMMARY:")), None)
    missing = summary is None
    if missing:
        tail = lines[-1][:150] if lines else "(empty reply)"
        summary = f"SUMMARY: NO-SUMMARY {tail}"

    bad = missing or hit_max_turns or "BLOCKED" in summary
    status = "FAIL" if bad else "OK"
    print(f"{status} turns={turns} tokens={total_in}/{total_out} | {summary[len('SUMMARY:'):].strip()}")

    if args.worktree:
        subprocess.run(["git", "-C", str(workdir), "add", "-A"], check=False)
        for dep in wt_symlinks:
            subprocess.run(["git", "-C", str(workdir), "rm", "-q", "--cached", "--ignore-unmatch", dep], check=False)
        stat = subprocess.check_output(["git", "-C", str(workdir), "diff", "--cached", "--stat"], text=True).strip()
        if stat:
            print(stat.splitlines()[-1])
        diff_quiet = subprocess.run(["git", "-C", str(workdir), "diff", "--cached", "--quiet"]).returncode
        if diff_quiet != 0:
            subprocess.run(
                [
                    "git", "-C", str(workdir),
                    "-c", "user.name=omniroute-worker",
                    "-c", "user.email=worker@localhost",
                    "commit", "-qm", f"worker({args.worktree}): {task_text[:60]}",
                ],
                check=False,
            )
        print(f"branch=worker/{args.worktree}")
    else:
        short = subprocess.check_output(["git", "-C", str(workdir), "status", "--short"], text=True).splitlines()
        print(f"{len(short)} files changed/new")

    sys.exit(2 if bad else 0)


if __name__ == "__main__":
    main()
