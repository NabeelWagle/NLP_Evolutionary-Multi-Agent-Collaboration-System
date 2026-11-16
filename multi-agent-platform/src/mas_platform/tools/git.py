"""Git operations restricted to repositories inside an agent workspace.

Push credentials are passed through a temporary Git process environment, never a
URL, persistent remote or command-line argument. Critical approval is in gateway.
"""
from __future__ import annotations

import base64
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

from ..core.schemas import ToolResult
from ..sandbox.manager import clean_env
from .gateway import Tool, ToolContext


def _scrub(text: str) -> str:
    token = os.environ.get("GITHUB_TOKEN", "")
    if token:
        text = text.replace(token, "***")
        encoded = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        text = text.replace(encoded, "***")
    return re.sub(r"https://[^@\s/]+@", "https://***@", text)


def _git(args: list[str], cwd, timeout: int = 60, auth: bool = False) -> tuple[int, str]:
    env = clean_env({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1",
                     "GIT_CONFIG_GLOBAL": os.devnull, "LC_ALL": "C"})
    token = os.environ.get("GITHUB_TOKEN", "")
    if auth and token:
        encoded = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                   GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {encoded}")
    try:
        location = []
        if (Path(cwd) / ".git").is_dir():
            location = [f"--git-dir={Path(cwd) / '.git'}", f"--work-tree={cwd}"]
        proc = subprocess.run(
            ["git", *location, "-c", f"core.hooksPath={os.devnull}", "-c", "credential.helper=",
             "-c", "http.followRedirects=false", *args],
            cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
        )
        output = proc.stdout if proc.returncode == 0 and proc.stdout else proc.stdout + proc.stderr
        return proc.returncode, _scrub(output.strip())
    except FileNotFoundError:
        return 127, "git is not installed"
    except subprocess.TimeoutExpired:
        return -1, "git command timed out"


def _repo(ctx: ToolContext, path: str):
    repo = ctx.sandbox.resolve(ctx.agent_id, path)
    # .git indirection could point Git at a repository outside the workspace.
    metadata = ctx.sandbox.resolve(ctx.agent_id, str(repo.relative_to(ctx.workspace)) + "/.git")
    if metadata.exists() and not metadata.is_dir():
        raise ValueError("Only repositories with a local .git directory are supported.")
    return repo


class GitCommit(Tool):
    name = "git_commit"
    description = "Stage changes and commit inside your workspace (initialises a repository if needed)."
    parameters = {
        "type": "object", "properties": {
            "message": {"type": "string"},
            "repo_path": {"type": "string", "default": "."},
        }, "required": ["message"],
    }

    def run(self, ctx: ToolContext, message: str, repo_path: str = ".") -> ToolResult:
        if not message.strip():
            return ToolResult(ok=False, error="Commit message must not be empty.")
        repo = _repo(ctx, repo_path)
        repo.mkdir(parents=True, exist_ok=True)
        if not (repo / ".git").exists():
            code, out = _git(["init", "-b", "main"], repo)
            if code:
                return ToolResult(ok=False, error=f"git init failed: {out}")
        for key, value in (("user.name", f"agent-{ctx.agent_id}"),
                           ("user.email", f"{ctx.agent_id}@agents.local")):
            code, out = _git(["config", "--local", key, value], repo)
            if code:
                return ToolResult(ok=False, error=f"git config failed: {out}")
        # Exclude secrets at any depth; reject them if they were already staged.
        exclusions = ["**/.env", "**/.env.*", "**/.venv/**", "**/__pycache__/**",
                      "**/_scratch/**", "**/inbox/**", "**/*.pem", "**/*.key"]
        code, out = _git(["add", "-A", "--", ".", *[f":(exclude,glob){x}" for x in exclusions]], repo)
        if code:
            return ToolResult(ok=False, error=f"git add failed: {out}")
        code, out = _git(["diff", "--cached", "--name-only", "-z"], repo)
        if code:
            return ToolResult(ok=False, error=f"git diff failed: {out}")
        staged = out.split("\0")
        if any(any(part in {".venv", "_scratch", "inbox", "__pycache__"} or
                       part == ".env" or part.startswith(".env.") for part in PurePosixPath(p).parts)
               or p.endswith((".pem", ".key")) for p in staged if p):
            return ToolResult(ok=False, error="Sensitive or runtime files are already staged; unstage them before committing.")
        code, out = _git(["diff", "--cached", "--quiet"], repo)
        if code == 0:
            hint = ""
            if any(f.is_file() for f in (repo / "inbox").rglob("*")):
                hint = " Files under inbox/ are never committed; copy them out first with copy_files."
            return ToolResult(ok=True, output="Nothing to commit (working tree clean)." + hint)
        if code != 1:
            return ToolResult(ok=False, error=f"git diff failed: {out}")
        code, out = _git(["-c", "commit.gpgsign=false", "commit", "-m", message], repo)
        if code:
            return ToolResult(ok=False, error=f"git commit failed: {out[-1500:]}")
        code, head = _git(["log", "--oneline", "-1"], repo)
        if code:
            return ToolResult(ok=False, error=f"git log failed: {head}")
        return ToolResult(ok=True, output=f"Committed: {head}")


class GitPush(Tool):
    name = "git_push"
    description = "Push committed changes to a GitHub HTTPS repository. Requires human approval."
    parameters = {
        "type": "object", "properties": {
            "remote_url": {"type": "string", "description": "https://github.com/owner/repo.git"},
            "branch": {"type": "string", "default": "main"},
            "repo_path": {"type": "string", "default": "."},
        }, "required": ["remote_url"],
    }
    critical = True

    def describe_call(self, args):
        # Never put a model-supplied credential URL in the approval audit.
        url = args.get("remote_url", "")
        target = url if re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+(?:\.git)?", url) else "(invalid GitHub URL)"
        return f"PUSH '{args.get('repo_path', '.')}' to {target} ({args.get('branch', 'main')})"

    def run(self, ctx: ToolContext, remote_url: str, branch: str = "main", repo_path: str = ".") -> ToolResult:
        if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", remote_url):
            return ToolResult(ok=False, error="Use a GitHub HTTPS URL without embedded credentials, query or fragment.")
        repo = _repo(ctx, repo_path)
        if not (repo / ".git").is_dir():
            return ToolResult(ok=False, error="Not a git repository. Call git_commit first.")
        if not branch or branch.startswith("-"):
            return ToolResult(ok=False, error="Invalid branch name.")
        code, _ = _git(["check-ref-format", f"refs/heads/{branch}"], repo)
        if code:
            return ToolResult(ok=False, error="Invalid branch name.")
        if not os.environ.get("GITHUB_TOKEN"):
            return ToolResult(ok=False, error="GITHUB_TOKEN is not configured; set it locally before pushing.")
        code, out = _git(["push", "--", remote_url, f"HEAD:refs/heads/{branch}"], repo, timeout=120, auth=True)
        if code:
            return ToolResult(ok=False, error=f"git push failed: {out[-1500:]}")
        return ToolResult(ok=True, output=f"Pushed to {remote_url} ({branch})\n{out[-1500:]}")
