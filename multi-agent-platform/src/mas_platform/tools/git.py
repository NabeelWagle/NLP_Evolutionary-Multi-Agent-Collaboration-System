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


GITHUB_URL = r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
URL_ERROR = "Use a GitHub HTTPS URL without embedded credentials, query or fragment."


def _valid_ref(kind: str, name: str, repo) -> bool:
    if not name or name.startswith("-"):
        return False
    return _git(["check-ref-format", f"refs/{kind}/{name}"], repo)[0] == 0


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
            "tag": {"type": "string", "description": "Optional tag made with git_tag to push as well, e.g. 'v1.0.0'."},
        }, "required": ["remote_url"],
    }
    critical = True

    def describe_call(self, args):
        # Never put a model-supplied credential URL in the approval audit.
        url = args.get("remote_url", "")
        target = url if re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+(?:\.git)?", url) else "(invalid GitHub URL)"
        tag = f", tag {args['tag']}" if args.get("tag") else ""
        return f"PUSH '{args.get('repo_path', '.')}' to {target} ({args.get('branch', 'main')}{tag})"

    def run(self, ctx: ToolContext, remote_url: str, branch: str = "main", repo_path: str = ".",
            tag: str = "") -> ToolResult:
        if not re.fullmatch(GITHUB_URL, remote_url):
            return ToolResult(ok=False, error=URL_ERROR)
        repo = _repo(ctx, repo_path)
        if not (repo / ".git").is_dir():
            return ToolResult(ok=False, error="Not a git repository. Call git_commit first.")
        if not _valid_ref("heads", branch, repo):
            return ToolResult(ok=False, error="Invalid branch name.")
        refs = [f"HEAD:refs/heads/{branch}"]
        if tag:
            if not _valid_ref("tags", tag, repo):
                return ToolResult(ok=False, error="Invalid tag name.")
            if _git(["rev-parse", "-q", "--verify", f"refs/tags/{tag}"], repo)[0]:
                return ToolResult(ok=False, error=f"Tag '{tag}' does not exist. Create it with git_tag first.")
            refs.append(f"refs/tags/{tag}:refs/tags/{tag}")
        if not os.environ.get("GITHUB_TOKEN"):
            return ToolResult(ok=False, error="GITHUB_TOKEN is not configured; set it locally before pushing.")
        code, out = _git(["push", "--", remote_url, *refs], repo, timeout=120, auth=True)
        if code:
            hint = (" The remote has commits you don't have; run git_pull first." if "fetch first" in out
                    or "non-fast-forward" in out else "")
            return ToolResult(ok=False, error=f"git push failed: {out[-1500:]}{hint}")
        pushed = f"{branch}, tag {tag}" if tag else branch
        return ToolResult(ok=True, output=f"Pushed to {remote_url} ({pushed})\n{out[-1500:]}")


class GitTag(Tool):
    name = "git_tag"
    description = ("Mark the latest commit with a version tag (e.g. 'v1.0.0') and an optional release note. "
                   "Without a tag it lists the existing tags. Push it with git_push(tag=...).")
    parameters = {
        "type": "object", "properties": {
            "tag": {"type": "string", "description": "Tag name, e.g. 'v1.0.0'. Leave empty to list tags."},
            "message": {"type": "string", "description": "Short release note stored in the tag."},
            "repo_path": {"type": "string", "default": "."},
        },
    }

    def run(self, ctx: ToolContext, tag: str = "", message: str = "", repo_path: str = ".") -> ToolResult:
        repo = _repo(ctx, repo_path)
        if not (repo / ".git").is_dir():
            return ToolResult(ok=False, error="Not a git repository. Call git_commit first.")
        if not tag:
            code, out = _git(["tag", "-n1", "--sort=-creatordate"], repo)
            return ToolResult(ok=code == 0, output=out or "(no tags yet)", error=None if code == 0 else out)
        if not _valid_ref("tags", tag, repo):
            return ToolResult(ok=False, error="Invalid tag name.")
        if _git(["rev-parse", "-q", "--verify", "HEAD"], repo)[0]:
            return ToolResult(ok=False, error="Nothing to tag yet; commit first.")
        if _git(["rev-parse", "-q", "--verify", f"refs/tags/{tag}"], repo)[0] == 0:
            return ToolResult(ok=False, error=f"Tag '{tag}' already exists; use a new version number.")
        code, out = _git(["-c", f"user.name=agent-{ctx.agent_id}", "-c", f"user.email={ctx.agent_id}@agents.local",
                          "-c", "tag.gpgsign=false", "tag", "-a", tag, "-m", message.strip() or tag], repo)
        if code:
            return ToolResult(ok=False, error=f"git tag failed: {out[-1500:]}")
        code, head = _git(["log", "--oneline", "-1"], repo)
        return ToolResult(ok=True, output=f"Tagged {tag} at {head}")


class GitPull(Tool):
    name = "git_pull"
    description = ("Bring commits from a GitHub HTTPS repository into your workspace repository (fast-forward only). "
                   "Use it before pushing when others may have pushed, or to get an existing project. "
                   "It never overwrites your uncommitted work; if histories have diverged it stops and says so.")
    parameters = {
        "type": "object", "properties": {
            "remote_url": {"type": "string", "description": "https://github.com/owner/repo.git"},
            "branch": {"type": "string", "default": "main"},
            "repo_path": {"type": "string", "default": "."},
        }, "required": ["remote_url"],
    }

    def run(self, ctx: ToolContext, remote_url: str, branch: str = "main", repo_path: str = ".") -> ToolResult:
        if not re.fullmatch(GITHUB_URL, remote_url):
            return ToolResult(ok=False, error=URL_ERROR)
        repo = _repo(ctx, repo_path)
        repo.mkdir(parents=True, exist_ok=True)
        if not (repo / ".git").exists():
            code, out = _git(["init", "-b", "main"], repo)
            if code:
                return ToolResult(ok=False, error=f"git init failed: {out}")
        if not _valid_ref("heads", branch, repo):
            return ToolResult(ok=False, error="Invalid branch name.")
        before = _git(["rev-parse", "-q", "--verify", "HEAD"], repo)
        code, out = _git(["fetch", "--no-tags", "--", remote_url, f"refs/heads/{branch}"], repo, timeout=120, auth=True)
        if code:
            return ToolResult(ok=False, error=f"git fetch failed: {out[-1500:]}")
        code, out = _git(["merge", "--ff-only", "FETCH_HEAD"] if before[0] == 0 else
                         ["checkout", "-B", _current_branch(repo), "FETCH_HEAD"], repo)
        if code == 0:   # version tags too; must not replace FETCH_HEAD before the merge above
            _git(["fetch", "--no-write-fetch-head", "--", remote_url, "refs/tags/*:refs/tags/*"],
                 repo, timeout=120, auth=True)
        if code:
            if "Not possible to fast-forward" in out or "diverg" in out:
                return ToolResult(ok=False, error="Your commits and the remote's have diverged. Not merged; "
                                                  "ask the human how to combine them.")
            return ToolResult(ok=False, error=f"git pull stopped, nothing was overwritten: {out[-1500:]}")
        code, head = _git(["log", "--oneline", "-1"], repo)
        same = before[0] == 0 and before[1] == _git(["rev-parse", "HEAD"], repo)[1]
        return ToolResult(ok=True, output=("Already up to date: " if same else "Updated to ") + head)


def _current_branch(repo) -> str:
    code, name = _git(["symbolic-ref", "--short", "HEAD"], repo)
    return name if code == 0 and name else "main"
