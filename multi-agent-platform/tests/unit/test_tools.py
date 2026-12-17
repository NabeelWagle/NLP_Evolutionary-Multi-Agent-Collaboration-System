"""First-batch tools: offline HTTP fixtures, real temporary Git repositories, no API key."""
from __future__ import annotations

import base64
import subprocess

import httpx
import pytest

from mas_platform.human.approvals import AutoHuman
from mas_platform.sandbox import SandboxManager, SandboxViolation
from mas_platform.sandbox.manager import clean_env
from mas_platform.tools import ToolContext, ToolGateway, default_tools
from mas_platform.tools import git, search


@pytest.fixture
def ctx(settings):
    sb = SandboxManager(settings.runtime_path, settings.sandbox)
    return ToolContext("coder", sb.workspace("coder"), sb, settings, AutoHuman())


def dispatch(ctx, name, **args):
    gateway = ToolGateway(default_tools())
    return gateway.dispatch(ctx, name, args, gateway.names())


@pytest.mark.parametrize("agent", ["../other", "/tmp/other", "a/b", "", "..", "C:\\test"])
def test_invalid_agent_ids(ctx, agent):
    with pytest.raises(SandboxViolation):
        ctx.sandbox.workspace(agent)


@pytest.mark.parametrize("path", ["../outside.txt", "/tmp/outside.txt", "C:\\outside.txt", "..\\other.txt"])
def test_invalid_paths(ctx, path):
    result = dispatch(ctx, "write_file", path=path, content="bad")
    assert not result.ok and "SandboxViolation" in result.error


def test_symlink_and_agent_root_escape(ctx, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("SECRET")
    (ctx.workspace / "escape").symlink_to(outside, target_is_directory=True)
    (ctx.workspace / "secret.txt").symlink_to(outside / "secret.txt")
    assert not dispatch(ctx, "read_file", path="escape/secret.txt").ok
    assert not dispatch(ctx, "write_file", path="escape/new.txt", content="bad").ok
    assert "SECRET" not in dispatch(ctx, "search_files", pattern="SECRET").output
    assert "secret.txt" not in dispatch(ctx, "list_files").output
    (ctx.sandbox.root / "linked").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SandboxViolation):
        ctx.sandbox.workspace("linked")
    other = ctx.sandbox.agent_dir("other")
    (other / "workspace").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SandboxViolation):
        ctx.sandbox.workspace("other")


def test_file_lifecycle_and_explicit_share(ctx):
    assert dispatch(ctx, "write_file", path="notes/a.md", content="Hello\n").ok
    assert dispatch(ctx, "append_file", path="notes/a.md", content="你好\n").ok
    assert dispatch(ctx, "update_file", path="notes/a.md", old="Hello", new="World").ok
    assert dispatch(ctx, "read_file", path="notes/a.md").output == "World\n你好\n"
    assert "notes/a.md:2:" in dispatch(ctx, "search_files", pattern="你好", path="notes").output
    assert "notes/a.md" in dispatch(ctx, "list_files").output
    assert not (ctx.sandbox.workspace("writer") / "notes/a.md").exists()
    copied = ctx.sandbox.share("coder", "notes/a.md", "writer")
    assert copied.read_text() == "World\n你好\n"
    assert dispatch(ctx, "delete_file", path="notes/a.md").ok
    assert not dispatch(ctx, "read_file", path="notes/a.md").ok


@pytest.mark.parametrize("name,args", [
    ("write_file", {"content": "x"}), ("append_file", {"content": "x"}),
    ("update_file", {"old": "x", "new": "y"}), ("read_file", {}),
])
@pytest.mark.parametrize("path", ["report.PDF", "brief.docx", "deck.PPTX"])
def test_document_formats_rejected(ctx, name, args, path):
    assert not dispatch(ctx, name, path=path, **args).ok


def test_unsupported_documents_cannot_be_copied_shared_or_exported(ctx):
    (ctx.workspace / "notes.md").write_text("# notes")
    (ctx.workspace / "report.pdf").write_text("%PDF-fake")
    assert "report.pdf" not in dispatch(ctx, "list_files").output
    assert not dispatch(ctx, "copy_files", source="report.pdf", destination="copy.pdf").ok
    assert not dispatch(ctx, "copy_files", source="notes.md", destination="copy.docx").ok
    with pytest.raises(ValueError, match="unsupported document format"):
        ctx.sandbox.share("coder", "report.pdf", "writer")
    assert "report.pdf" not in dict(ctx.sandbox.list_outputs("coder"))
    # an HTML file that exists (asked for / approved) is listed, shared and exported like any output
    (ctx.workspace / "slides.html").write_text("<html>slides</html>")
    assert "slides.html" in dict(ctx.sandbox.list_outputs("coder"))
    assert ctx.sandbox.share("coder", "slides.html", "writer").is_file()


def test_size_limits_cover_all_mutations(ctx):
    ctx.settings.sandbox.max_file_kb = 1
    assert not dispatch(ctx, "append_file", path="new.txt", content="好" * 400).ok
    assert not (ctx.workspace / "new.txt").exists()
    assert not dispatch(ctx, "write_file", path="new.txt", content="x" * 1025).ok
    assert dispatch(ctx, "write_file", path="a.txt", content="x" * 1024).ok
    assert not dispatch(ctx, "append_file", path="a.txt", content="x").ok
    assert not dispatch(ctx, "update_file", path="a.txt", old="x", new="xx").ok
    assert (ctx.workspace / "a.txt").stat().st_size == 1024
    (ctx.workspace / "large.txt").write_text("x" * 1025)
    assert not dispatch(ctx, "read_file", path="large.txt").ok
    assert not dispatch(ctx, "update_file", path="large.txt", old="x", new="y").ok
    assert "large.txt" not in dispatch(ctx, "search_files", pattern="x").output


def test_search_and_update_errors(ctx):
    assert not dispatch(ctx, "search_files", pattern="[").ok
    assert not dispatch(ctx, "search_files", pattern="x", path="missing").ok
    dispatch(ctx, "write_file", path="a.txt", content="one one")
    assert not dispatch(ctx, "update_file", path="a.txt", old="", new="x").ok
    assert not dispatch(ctx, "update_file", path="a.txt", old="missing", new="x").ok
    assert dispatch(ctx, "update_file", path="a.txt", old="one", new="two").ok
    assert (ctx.workspace / "a.txt").read_text() == "two one"
    (ctx.workspace / "many.txt").write_text("hit\n" * 200)
    assert len(dispatch(ctx, "search_files", pattern="hit").output.splitlines()) == 100


@pytest.mark.parametrize("human", [None, AutoHuman(approve_all=False)])
@pytest.mark.parametrize("tool,args", [("delete_file", {"path": "a.txt"}),
                                       ("git_push", {"remote_url": "https://github.com/a/b.git"})])
def test_critical_tools_require_approval(ctx, human, tool, args, monkeypatch):
    (ctx.workspace / "a.txt").write_text("keep")
    ctx.human = human
    monkeypatch.setattr(git, "_git", lambda *a, **kw: pytest.fail("must not execute Git"))
    assert not dispatch(ctx, tool, **args).ok
    assert (ctx.workspace / "a.txt").exists()


def test_clean_environment(ctx, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "model-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "github-secret")
    assert "LLM_API_KEY" not in clean_env() and "GITHUB_TOKEN" not in clean_env()
    result = ctx.sandbox.run_command("coder", ["python", "-c",
        "import os; print(os.getenv('LLM_API_KEY')); print(os.getenv('GITHUB_TOKEN'))"])
    assert result.exit_code == 0 and result.stdout == "None\nNone\n"


def http_fixture(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    def get(url, **kwargs):
        with real_client(transport=transport) as client:
            return client.get(url, **kwargs)
    def post(url, **kwargs):
        with real_client(transport=transport) as client:
            return client.post(url, **kwargs)
    from contextlib import contextmanager
    @contextmanager
    def stream(method, url, **kwargs):
        with real_client(transport=transport) as client:
            with client.stream(method, url, **kwargs) as response:
                yield response
    monkeypatch.setattr(search.httpx, "get", get)
    monkeypatch.setattr(search.httpx, "post", post)
    monkeypatch.setattr(search.httpx, "stream", stream)


def test_search_parsing_and_bing_fallback(ctx, monkeypatch):
    def ddg(req):
        return httpx.Response(200, text='<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa">Python</a><a class="result__snippet">A <b>language</b></a>')
    http_fixture(monkeypatch, ddg)
    result = dispatch(ctx, "web_search", query="Python")
    assert result.ok and "Python | https://example.com/a | A language" in result.output
    calls = []
    def fallback(req):
        calls.append(req.url.host)
        if req.url.host == "html.duckduckgo.com":
            raise httpx.ConnectError("offline")
        return httpx.Response(200, text=(
            '<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u='
            'a1aHR0cHM6Ly9leGFtcGxlLmNvbS8">Example &amp; result</a></h2>'
            '<p>A <b>useful</b> snippet</p></li>'
        ))
    http_fixture(monkeypatch, fallback)
    result = dispatch(ctx, "web_search", query="Python tutorial")   # a new query, not the cached one
    assert result.ok and "Example & result | https://example.com/ | A useful snippet" in result.output
    assert calls == ["html.duckduckgo.com", "www.bing.com"]
    assert not dispatch(ctx, "web_search", query=" ").ok


def test_search_falls_back_to_wikipedia_after_bing(ctx, monkeypatch):
    calls = []
    def fallback(req):
        calls.append(req.url.host)
        if req.url.host != "en.wikipedia.org":
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json={"query": {"search": [{"title": "Python language", "snippet": "<b>Code</b>"}]}})
    http_fixture(monkeypatch, fallback)
    result = dispatch(ctx, "web_search", query="Python")
    assert result.ok and "Python_language" in result.output
    assert calls == ["html.duckduckgo.com", "www.bing.com", "en.wikipedia.org"]


def test_search_no_results(ctx, monkeypatch):
    http_fixture(monkeypatch, lambda req: httpx.Response(200, json={}))
    assert not dispatch(ctx, "web_search", query="missing").ok


def test_fetch_html_truncation_and_errors(ctx, monkeypatch):
    html = '<title>Example</title><nav><ul><li>menu</li></ul></nav><script>SECRET</script><article><p>Hello &amp; world</p>' + 'x' * 1000 + '</article>'
    http_fixture(monkeypatch, lambda req: httpx.Response(200, text=html, headers={"content-type": "text/html"}))
    result = dispatch(ctx, "fetch_url", url="https://example.com", max_chars=500)
    assert result.ok and "# Example" in result.output and "Hello & world" in result.output
    assert "SECRET" not in result.output and "menu" not in result.output and "truncated" in result.output
    assert "- " not in result.output
    assert not dispatch(ctx, "fetch_url", url="file:///etc/passwd").ok
    http_fixture(monkeypatch, lambda req: httpx.Response(200, content=b"pdf", headers={"content-type": "application/pdf"}))
    assert not dispatch(ctx, "fetch_url", url="https://example.com").ok
    http_fixture(monkeypatch, lambda req: httpx.Response(404))
    assert not dispatch(ctx, "fetch_url", url="https://example.com").ok
    def timeout(req):
        raise httpx.ReadTimeout("timeout")
    http_fixture(monkeypatch, timeout)
    assert "Download failed" in dispatch(ctx, "fetch_url", url="https://example.com").error


def test_fetch_download_limit(ctx, monkeypatch):
    http_fixture(monkeypatch, lambda req: httpx.Response(200, content=b"x" * (2 * 1024 * 1024 + 1), headers={"content-type": "text/plain"}))
    assert "2 MB" in dispatch(ctx, "fetch_url", url="https://example.com").error


def test_real_git_commit_and_empty_commit(ctx):
    (ctx.workspace / "answer.md").write_text("answer")
    (ctx.workspace / ".env").write_text("SECRET=do-not-stage")
    (ctx.workspace / "nested").mkdir()
    (ctx.workspace / "nested/.env").write_text("SECRET=do-not-stage")
    result = dispatch(ctx, "git_commit", message="Create answer")
    assert result.ok, result.error
    code, files = git._git(["ls-tree", "-r", "--name-only", "HEAD"], ctx.workspace)
    assert code == 0 and files == "answer.md"
    assert "Nothing to commit" in dispatch(ctx, "git_commit", message="Again").output
    assert not dispatch(ctx, "git_commit", message=" ").ok
    code, author = git._git(["log", "-1", "--format=%an"], ctx.workspace)
    assert code == 0 and author == "agent-coder"


def test_git_staging_failure_and_gitfile_rejected(ctx, monkeypatch):
    (ctx.workspace / ".git").mkdir()
    def fail_add(args, cwd, **kwargs):
        return (1, "stage error") if args[0] == "add" else (0, "")
    monkeypatch.setattr(git, "_git", fail_add)
    assert "git add failed" in dispatch(ctx, "git_commit", message="x").error
    (ctx.workspace / ".git").rmdir()
    (ctx.workspace / ".git").write_text("gitdir: /tmp/external")
    assert not dispatch(ctx, "git_commit", message="x").ok


def test_git_push_validation_and_authentication(ctx, monkeypatch):
    (ctx.workspace / ".git").mkdir()
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    seen = []
    def fake(args, cwd, **kwargs):
        seen.append((args, kwargs))
        return 0, "ok"
    monkeypatch.setattr(git, "_git", fake)
    assert dispatch(ctx, "git_push", remote_url="https://github.com/owner/repo.git", branch="feature/work").ok
    assert seen[-1][0][-1] == "HEAD:refs/heads/feature/work" and seen[-1][1]["auth"]
    for url in ["https://evil.com/a/b", "https://github.com.evil.com/a/b", "https://token@github.com/a/b", "https://github.com/a/b?q=x"]:
        assert not dispatch(ctx, "git_push", remote_url=url).ok
    assert not dispatch(ctx, "git_push", remote_url="https://github.com/a/b", branch="--all").ok
    monkeypatch.delenv("GITHUB_TOKEN")
    assert "not configured" in dispatch(ctx, "git_push", remote_url="https://github.com/a/b").error


def test_git_token_not_in_argv_config_or_output(ctx, monkeypatch):
    token = "secret-test-token"
    monkeypatch.setenv("GITHUB_TOKEN", token)
    encoded = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    def fake_run(argv, **kwargs):
        assert token not in repr(argv) and encoded not in repr(argv)
        env = kwargs["env"]
        assert "GITHUB_TOKEN" not in env and env["GIT_CONFIG_VALUE_0"].endswith(encoded)
        return subprocess.CompletedProcess(argv, 1, "", f"failed {token} AUTHORIZATION: basic {encoded}")
    monkeypatch.setattr(git.subprocess, "run", fake_run)
    code, out = git._git(["push", "https://github.com/a/b"], ctx.workspace, auth=True)
    assert code == 1 and token not in out and encoded not in out


def test_git_failures_are_results(ctx, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("git")
    monkeypatch.setattr(git.subprocess, "run", missing)
    assert git._git(["status"], ctx.workspace)[0] == 127
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("git", 1)
    monkeypatch.setattr(git.subprocess, "run", timeout)
    assert "timed out" in git._git(["status"], ctx.workspace)[1]


def test_mock_agent_search_to_git_commit(settings, monkeypatch):
    """Exercise agent dispatch, HTTP tools, files, and a real Git commit together."""
    from mas_platform.app import build_platform
    from mas_platform.core.schemas import Task
    from mas_platform.llm import LLMResponse, MockLLMClient, ToolCall
    def pages(req):
        if req.url.host == "html.duckduckgo.com":
            return httpx.Response(200, text='<a class="result__a" href="https://example.com/python">Python creator</a>')
        return httpx.Response(200, text='<title>Python</title><p>Guido van Rossum created Python.</p>', headers={"content-type": "text/html"})
    http_fixture(monkeypatch, pages)
    steps = [
        ("web_search", {"query": "Python creator"}),
        ("fetch_url", {"url": "https://example.com/python"}),
        ("write_file", {"path": "python.md", "content": "Guido van Rossum created Python.\n"}),
        ("append_file", {"path": "python.md", "content": "Source: https://example.com/python\n"}),
        ("search_files", {"pattern": "Guido", "path": "python.md"}),
        ("git_commit", {"message": "Document Python creator"}),
    ]
    results = []
    def script(messages, tools):
        if tools is None:
            return LLMResponse(content='{"summary":"created report", "lesson":"cite sources", "tags":["web"]}')
        tool_messages = [m for m in messages if m["role"] == "tool"]
        index = len(tool_messages)
        if index:
            results.append(tool_messages[-1]["content"])
        name, args = steps[index] if index < len(steps) else ("finish", {"answer": "Created python.md", "success": True})
        return LLMResponse(content="", tool_calls=[ToolCall(id=f"step-{index}", name=name, arguments=args)])
    settings.agents = [spec.model_copy(update={"tools": [*spec.tools, "web_search", "fetch_url"]})
                       if spec.id == "coder" else spec for spec in settings.agents]
    platform = build_platform(settings=settings, llm=MockLLMClient(script), human_mode="auto_approve")
    agent = platform.registry.get("coder")
    result = agent.run_task(Task(goal="Research Python, save and commit a report", assignee="coder"))
    assert result.success and "Source:" in (agent.workspace / "python.md").read_text()
    assert any("Guido" in entry for entry in results)
    assert any("Committed:" in entry for entry in results)
    code, tree = git._git(["ls-tree", "--name-only", "HEAD"], agent.workspace)
    assert code == 0 and tree == "python.md"


def test_pre_staged_secret_is_rejected(ctx):
    (ctx.workspace / ".env").write_text("SECRET")
    assert git._git(["init", "-b", "main"], ctx.workspace)[0] == 0
    assert git._git(["add", ".env"], ctx.workspace)[0] == 0
    result = dispatch(ctx, "git_commit", message="Should refuse")
    assert not result.ok and "already staged" in result.error


def test_git_push_failure_result_and_url_log_redaction(ctx, monkeypatch):
    (ctx.workspace / ".git").mkdir()
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(git, "_git", lambda args, cwd, **kw: (1, "network unavailable") if args[0] == "push" else (0, ""))
    assert "git push failed" in dispatch(ctx, "git_push", remote_url="https://github.com/a/b").error
    gateway = ToolGateway(default_tools())
    ctx.human = AutoHuman(approve_all=False)
    gateway.dispatch(ctx, "git_push", {"remote_url": "https://test-token@github.com/a/b"}, gateway.names())
    assert "test-token" not in repr(gateway.call_log)
    assert "test-token" not in repr(ctx.human.decisions)


def test_git_cannot_redirect_worktree_outside_workspace(ctx, tmp_path):
    outside = tmp_path / "outside-repo"
    outside.mkdir()
    (outside / "private.txt").write_text("PRIVATE")
    assert git._git(["init", "-b", "main"], ctx.workspace)[0] == 0
    assert git._git(["config", "--local", "core.worktree", str(outside)], ctx.workspace)[0] == 0
    (ctx.workspace / "answer.md").write_text("answer")
    result = dispatch(ctx, "git_commit", message="Stay inside workspace")
    assert result.ok, result.error
    code, files = git._git(["ls-tree", "--name-only", "HEAD"], ctx.workspace)
    assert code == 0 and files == "answer.md"


def test_copy_files_brings_a_shared_project_out_of_the_inbox(ctx):
    ctx.sandbox.workspace("dev")
    files = {"booking/app.py": "print('hi')\n", "booking/tests/test_app.py": "def test(): pass\n",
             "README.md": "# Booking\n"}
    for rel, body in files.items():
        p = ctx.sandbox.workspace("dev") / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        ctx.sandbox.share("dev", rel, "coder")
    assert "copy them out first" in dispatch(ctx, "git_commit", message="v1").output   # inbox is ignored
    out = dispatch(ctx, "copy_files", source="inbox/dev", destination=".")
    assert out.ok and "Copied 3 file(s)" in out.output
    assert {rel: (ctx.workspace / rel).read_text() for rel in files} == files
    assert dispatch(ctx, "git_commit", message="v1").output.startswith("Committed:")
    committed = subprocess.run(["git", "ls-files"], cwd=ctx.workspace, capture_output=True, text=True).stdout
    assert set(committed.split()) == set(files)                    # inbox copies stay out of git
    assert dispatch(ctx, "copy_files", source="README.md", destination="docs/README.md").ok
    assert (ctx.workspace / "docs/README.md").read_text() == "# Booking\n"


@pytest.mark.parametrize("source,destination", [
    ("missing", "x"), ("inbox", "inbox/sub"), ("README.md", "README.md"), ("README.md", "../out.md"),
    ("empty.txt", "README.md"),
])
def test_copy_files_rejects_bad_requests(ctx, source, destination):
    (ctx.workspace / "inbox").mkdir()
    (ctx.workspace / "inbox/a.txt").write_text("a")
    (ctx.workspace / "README.md").write_text("r")
    (ctx.workspace / "empty.txt").write_text("")
    assert not dispatch(ctx, "copy_files", source=source, destination=destination).ok
    assert (ctx.workspace / "README.md").read_text() == "r"


URL = "https://github.com/team/booking.git"


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """A local bare repository standing in for GitHub: every Git call sees its path instead of URL."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    real = git._git
    monkeypatch.setattr(git, "_git", lambda args, cwd, **kw: real([str(bare) if a == URL else a for a in args], cwd, **kw))
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    return bare


def other_dev_pushes(remote, tmp_path, name, body):
    """Somebody else commits to the remote, as a teammate would on GitHub."""
    clone = tmp_path / f"clone-{len(list(tmp_path.glob('clone-*')))}"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    (clone / name).write_text(body)
    run = lambda *a: subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", *a], cwd=clone, check=True)
    run("add", "-A"); run("commit", "-q", "-m", f"add {name}"); run("push", "-q", "origin", "HEAD:main")


def remote_has(remote, ref):
    return subprocess.run(["git", "rev-parse", "-q", "--verify", ref], cwd=remote, capture_output=True).returncode == 0


def test_tag_and_push_a_release(ctx, remote):
    assert not dispatch(ctx, "git_tag", tag="v1.0.0").ok                     # no repository yet
    (ctx.workspace / "app.py").write_text("print('v1')\n")
    assert dispatch(ctx, "git_commit", message="first release").ok
    assert dispatch(ctx, "git_tag").output == "(no tags yet)"
    out = dispatch(ctx, "git_tag", tag="v1.0.0", message="Booking system 1.0: book, cancel, availability")
    assert out.ok and out.output.startswith("Tagged v1.0.0")
    assert not dispatch(ctx, "git_tag", tag="v1.0.0").ok                     # versions are not reused
    for bad in ("-v2", "v 2", "v2..0", "v2~"):
        assert not dispatch(ctx, "git_tag", tag=bad).ok
    assert "Booking system 1.0" in dispatch(ctx, "git_tag").output
    assert "does not exist" in dispatch(ctx, "git_push", remote_url=URL, tag="v9").error
    assert dispatch(ctx, "git_push", remote_url=URL, tag="v1.0.0").ok
    assert remote_has(remote, "refs/heads/main") and remote_has(remote, "refs/tags/v1.0.0")
    assert ", tag v1.0.0" in git.GitPush().describe_call({"remote_url": URL, "tag": "v1.0.0"})


def test_pull_before_push_when_the_remote_moved_on(ctx, remote, tmp_path):
    (ctx.workspace / "app.py").write_text("v1\n")
    dispatch(ctx, "git_commit", message="v1")
    assert dispatch(ctx, "git_push", remote_url=URL).ok
    other_dev_pushes(remote, tmp_path, "CHANGELOG.md", "hotfix\n")
    (ctx.workspace / "notes.md").write_text("draft\n")                       # uncommitted, unrelated
    assert "Already up to date" not in (out := dispatch(ctx, "git_pull", remote_url=URL)).output and out.ok
    assert (ctx.workspace / "CHANGELOG.md").read_text() == "hotfix\n"
    assert (ctx.workspace / "notes.md").read_text() == "draft\n"
    assert "Already up to date" in dispatch(ctx, "git_pull", remote_url=URL).output
    (ctx.workspace / "app.py").write_text("v2\n")
    dispatch(ctx, "git_commit", message="v2")
    assert dispatch(ctx, "git_push", remote_url=URL).ok                      # fast-forward now


def test_push_rejected_then_diverged_pull_stops(ctx, remote, tmp_path):
    (ctx.workspace / "app.py").write_text("v1\n")
    dispatch(ctx, "git_commit", message="v1")
    dispatch(ctx, "git_push", remote_url=URL)
    other_dev_pushes(remote, tmp_path, "theirs.md", "theirs\n")
    (ctx.workspace / "app.py").write_text("mine\n")
    dispatch(ctx, "git_commit", message="mine")
    push = dispatch(ctx, "git_push", remote_url=URL)
    assert not push.ok and "run git_pull first" in push.error
    pull = dispatch(ctx, "git_pull", remote_url=URL)
    assert not pull.ok and "diverged" in pull.error
    assert (ctx.workspace / "app.py").read_text() == "mine\n" and not (ctx.workspace / "theirs.md").exists()


def test_pull_into_an_empty_workspace_and_never_over_local_edits(ctx, remote, tmp_path):
    other_dev_pushes(remote, tmp_path, "app.py", "remote v1\n")
    subprocess.run(["git", "tag", "v1.0.0", "main"], cwd=remote, check=True)
    out = dispatch(ctx, "git_pull", remote_url=URL, repo_path="booking")
    assert out.ok and (ctx.workspace / "booking/app.py").read_text() == "remote v1\n"
    assert "v1.0.0" in dispatch(ctx, "git_tag", repo_path="booking").output   # versions come along
    other_dev_pushes(remote, tmp_path, "app.py", "remote v2\n")
    (ctx.workspace / "booking/app.py").write_text("local edit\n")            # not committed
    out = dispatch(ctx, "git_pull", remote_url=URL, repo_path="booking")
    assert not out.ok and "nothing was overwritten" in out.error
    assert (ctx.workspace / "booking/app.py").read_text() == "local edit\n"
    for url in ("https://gitlab.com/a/b", "https://user:pw@github.com/a/b", "file:///tmp/x"):
        assert not dispatch(ctx, "git_pull", remote_url=url).ok
