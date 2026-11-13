"""Emptying an existing file is treated like deleting it: the human must approve first."""
from __future__ import annotations

import pytest

from mas_platform.human.approvals import AutoHuman
from mas_platform.sandbox import SandboxManager
from mas_platform.tools import ToolContext, ToolGateway, default_tools


@pytest.fixture
def ctx(settings):
    sb = SandboxManager(settings.runtime_path, settings.sandbox)
    return ToolContext("writer", sb.workspace("writer"), sb, settings, AutoHuman(approve_all=False))


def dispatch(ctx, name, **args):
    gateway = ToolGateway(default_tools())
    return gateway.dispatch(ctx, name, args, gateway.names())


@pytest.mark.parametrize("tool,args", [("write_file", {"path": "note.md", "content": "  \n"}),
                                       ("update_file", {"path": "note.md", "old": "keep me", "new": ""})])
def test_emptying_a_file_needs_approval(ctx, tool, args):
    (ctx.workspace / "note.md").write_text("keep me")
    result = dispatch(ctx, tool, **args)
    assert not result.ok and "denied" in result.error
    assert (ctx.workspace / "note.md").read_text() == "keep me"
    assert "EMPTY file 'note.md'" in ctx.human.approvals_requested[-1][1]


def test_emptying_runs_when_approved(ctx):
    (ctx.workspace / "note.md").write_text("keep me")
    ctx.human = AutoHuman(approve_all=True)
    assert dispatch(ctx, "write_file", path="note.md", content="").ok
    assert len(ctx.human.approvals_requested) == 1


def test_normal_writes_do_not_ask(ctx):
    assert dispatch(ctx, "write_file", path="new.md", content="").ok          # new empty file
    assert dispatch(ctx, "write_file", path="new.md", content="hello").ok     # filling an empty file
    assert dispatch(ctx, "write_file", path="new.md", content="bye").ok       # normal overwrite
    assert dispatch(ctx, "update_file", path="new.md", old="bye", new="hi").ok
    assert ctx.human.approvals_requested == []


# ---- deletes done from code (run_python / run_tests) need approval too --------------------------

@pytest.fixture
def coder(settings):
    sb = SandboxManager(settings.runtime_path, settings.sandbox)
    c = ToolContext("coder", sb.workspace("coder"), sb, settings, AutoHuman(approve_all=False))
    (c.workspace / "keep.md").write_text("important")
    (c.workspace / "sub").mkdir()
    (c.workspace / "sub" / "data.txt").write_text("numbers")
    return c


@pytest.mark.parametrize("code", [
    "import os; os.remove('keep.md')",
    "import shutil; shutil.rmtree('sub')",
    "open('keep.md', 'w').close()",                       # emptying counts as deleting
])
def test_code_deletes_are_restored_when_denied(coder, code):
    result = dispatch(coder, "run_python", code=code)
    assert not result.ok and "restored" in result.error
    assert (coder.workspace / "keep.md").read_text() == "important"
    assert (coder.workspace / "sub" / "data.txt").read_text() == "numbers"
    assert "Keep these changes?" in coder.human.approvals_requested[-1][1]


def test_code_deletes_kept_when_approved(coder):
    coder.human = AutoHuman(approve_all=True)
    assert dispatch(coder, "run_python", code="import os; os.remove('keep.md')").ok
    assert not (coder.workspace / "keep.md").exists()


def test_code_that_deletes_nothing_does_not_ask(coder):
    result = dispatch(coder, "run_python", code="open('new.txt', 'w').write('hi'); print(1)")
    assert result.ok
    assert coder.human.approvals_requested == []
