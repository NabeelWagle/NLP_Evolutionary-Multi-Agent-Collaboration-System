"""Scenario teams (Mid Test), file sharing between agents, local workspace guard, export for grading."""
from __future__ import annotations

import json

import pytest

from mas_platform.app import build_platform
from mas_platform.export import export_team
from mas_platform.human.approvals import AutoHuman
from mas_platform.llm import MockLLMClient
from mas_platform.orchestration.planner import Plan, Planner, SubtaskPlan
from mas_platform.sandbox import SandboxManager
from mas_platform.settings import list_teams, load_settings
from mas_platform.tools import ToolContext, ToolGateway, default_tools

TEAMS = {"software": ["lead", "dev", "qa", "release"],
         "newsroom": ["chief_editor", "reporter", "fact_checker", "editor"],
         "fund": ["fund_manager", "research", "risk", "marketing"]}


@pytest.mark.parametrize("team,ids", TEAMS.items())
def test_scenario_teams_load_with_exact_ids_and_own_folder(team, ids, team_cfg):
    s = load_settings(config_dir=team_cfg, team=team)
    assert [a.id for a in s.agents] == ids
    assert s.coordinator == ids[0]
    assert s.runtime_path.parts[-2:] == ("teams", team)
    assert all(a.description.startswith("You are") for a in s.agents)


def test_list_teams_and_unknown_team(team_cfg):
    assert [n for n, _ in list_teams(team_cfg)][:1] == ["general"]
    assert {"software", "newsroom", "fund"} <= {n for n, _ in list_teams(team_cfg)}
    with pytest.raises(ValueError):
        load_settings(config_dir=team_cfg, team="nope")


def _team_settings(team, tmp_path):
    s = load_settings(config_dir=tmp_path / "configs", team=team)
    s.runtime.root_dir = str(tmp_path / "runtime")
    s.llm.provider = "mock"
    s.sandbox.backend = "local"
    return s


def test_platform_uses_team_coordinator(tmp_path, team_cfg):
    p = build_platform(_team_settings("newsroom", team_cfg.parent), llm=MockLLMClient([]), human=AutoHuman())
    assert p.controller.manager_id == "chief_editor"
    assert p.router.coordinator == "chief_editor"
    assert p.registry.ids() == TEAMS["newsroom"]


def test_coordinator_keeps_its_own_subtasks_in_bidding():
    bid = json.dumps({"bids": [{"id": "s1", "score": 10}, {"id": "s2", "score": 10}]})
    llm = MockLLMClient([bid, bid, bid])
    planner = Planner(llm, "", ["lead", "dev", "release"], fallback_agent="lead")
    plan = Plan(goal="g", subtasks=[SubtaskPlan(id="s1", goal="spec", assignee="lead"),
                                    SubtaskPlan(id="s2", goal="ship", assignee="release")])
    specs = {a: type("S", (), {"id": a, "role": a, "description": "", "tools": []})() for a in ("lead", "dev", "release")}
    out = planner.negotiate(plan, specs)
    assert out.subtasks[0].assignee == "lead"        # not auctioned away from the coordinator
    assert out.subtasks[1].assignee == "release"     # tie -> planner's pick keeps it


def test_share_file_tool_and_team_files_note(tmp_path, team_cfg):
    p = build_platform(_team_settings("software", team_cfg.parent), llm=MockLLMClient([]), human=AutoHuman())
    dev = p.registry.get("dev")
    (p.sandbox.workspace("dev") / "app.py").write_text("print('hi')")
    ok = dev._share("app.py", "qa")
    assert ok.ok and (p.sandbox.workspace("qa") / "inbox" / "dev" / "app.py").read_text() == "print('hi')"
    assert not dev._share("app.py", "nobody").ok
    (dev.workspace / "slides.html").write_text("<html>slides</html>")
    assert dev._share("slides.html", "qa").ok                  # HTML that exists was asked for / approved
    (dev.workspace / "report.pdf").write_text("%PDF")
    assert not dev._share("report.pdf", "qa").ok              # PDF/Word/PPT never
    note = p.team_files()
    assert "dev: app.py" in note and "inbox" not in note.split("\n", 3)[-1].split(":", 1)[0]


def test_export_writes_transcript_outputs_memory_and_zip(tmp_path, team_cfg):
    s = _team_settings("fund", team_cfg.parent)
    p = build_platform(s, llm=MockLLMClient([]), human=AutoHuman())
    p.bus.post("group:main", "human", "Invest HKD 1M for me")
    (p.sandbox.workspace("research") / "notes.md").write_text("# notes")
    (p.sandbox.workspace("research") / "slides.html").write_text("<html>slides</html>")
    (p.sandbox.workspace("research") / "report.pdf").write_text("%PDF")
    folder, zip_path = export_team(s)
    assert "Invest HKD 1M for me" in (folder / "transcript.md").read_text()
    assert (folder / "outputs" / "research" / "notes.md").exists()
    assert (folder / "outputs" / "research" / "slides.html").exists()
    assert not (folder / "outputs" / "research" / "report.pdf").exists()
    assert (folder / "memory" / "risk.md").exists() and "fund_manager" in (folder / "team.md").read_text()
    assert zip_path.exists() and zip_path.suffix == ".zip"


# ---- local sandbox guard: code can't leave its own workspace (no Docker needed) ------------------

@pytest.fixture
def two_agents(settings):
    sb = SandboxManager(settings.runtime_path, settings.sandbox)
    ctx = ToolContext("coder", sb.workspace("coder"), sb, settings, AutoHuman())
    (sb.workspace("writer") / "secret.md").write_text("private")
    return ctx


def run(ctx, code):
    g = ToolGateway(default_tools())
    return g.dispatch(ctx, "run_python", {"code": code}, g.names())


@pytest.mark.parametrize("code", [
    "print(open('../../writer/workspace/secret.md').read())",
    "import os; print(os.listdir('../../writer/workspace'))",
    "open('../../writer/workspace/x.md', 'w').write('x')",
    "import subprocess; subprocess.run(['cat', '../../writer/workspace/secret.md'])",
    "import os; os.system('ls')",
    "import subprocess, sys; subprocess.run([sys.executable, '-c', "
    "\"print(open('../../writer/workspace/secret.md').read())\"], check=True)",
])
def test_code_cannot_reach_other_agents(two_agents, code):
    result = run(two_agents, code)
    assert not result.ok
    assert "private" not in result.output.split("--- stderr ---")[0]
    assert not (two_agents.sandbox.workspace("writer") / "x.md").exists()


def test_code_works_normally_inside_its_workspace(two_agents):
    code = ("import json, sqlite3, tempfile; open('a.json','w').write(json.dumps([1]));"
            "c = sqlite3.connect('db.sqlite'); c.execute('create table t(x)'); c.close();"
            "tempfile.NamedTemporaryFile().write(b'x'); print(open('a.json').read())")
    result = run(two_agents, code)
    assert result.ok, result.output
    assert "[1]" in result.output


def test_shared_files_keep_their_folders(tmp_path, team_cfg):
    p = build_platform(_team_settings("software", team_cfg.parent), llm=MockLLMClient([]), human=AutoHuman())
    ws = p.sandbox.workspace("dev")
    files = {"README.md": "root", "booking/README.md": "pkg", "booking/__init__.py": "a",
             "booking/tests/__init__.py": "b", "booking/tests/test_app.py": "t"}
    for rel, body in files.items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(body)
    for rel in files:
        assert p.sandbox.share("dev", rel, "release").is_file()
    inbox = p.sandbox.workspace("release") / "inbox" / "dev"
    assert {f.relative_to(inbox).as_posix(): f.read_text() for f in inbox.rglob("*") if f.is_file()} == files
    out = p.registry.get("dev")._share("booking/tests/test_app.py", "qa")
    assert out.ok and "inbox/dev/booking/tests/test_app.py" in out.output
    assert not p.registry.get("dev")._share("booking", "qa").ok      # a folder is not a file
