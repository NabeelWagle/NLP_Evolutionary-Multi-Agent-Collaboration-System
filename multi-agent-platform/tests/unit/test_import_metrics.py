"""Importing a team from a test's role file; run log + scenario metrics; fresh start."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import yaml

from mas_platform.app import build_platform
from mas_platform import cli
from mas_platform.core.runlog import read_runs, runs_path
from mas_platform.evaluation.metrics import scenario_metrics, scenario_report_markdown
from mas_platform.export import export_team, reset_team, team_metrics
from mas_platform.human.approvals import AutoHuman
from mas_platform.llm import LLMResponse, MockLLMClient
from mas_platform.settings import load_settings
from mas_platform.teams import build_team, import_team, parse_role_file, tools_for

ROLE_FILE = """# Scenario 9: Research Lab

The group consists of **3 agents**.

| Agent ID | Role |
|---|---|
| `pi` | Principal Investigator |
| `analyst` | Data Analyst |
| `writer` | Science Writer |

## Principal Investigator (pi)

```text
You are the principal investigator. You set the research question and decide.
```

## Data Analyst (analyst)

```text
You are the data analyst. You clean data,
run statistics and report findings.
```

## Science Writer (writer)

```text
You are the science writer. You explain results to the public.
```
"""


def test_parse_role_file_keeps_order_ids_and_prompts():
    parsed = parse_role_file(ROLE_FILE)
    assert parsed["title"] == "Research Lab"
    assert [a["id"] for a in parsed["agents"]] == ["pi", "analyst", "writer"]
    assert parsed["agents"][1]["role"] == "Data Analyst"
    assert parsed["agents"][1]["prompt"] == "You are the data analyst. You clean data, run statistics and report findings."


def test_build_team_picks_coordinator_tools_and_limits():
    team = build_team(ROLE_FILE)
    assert team["name"] == "research_lab" and team["coordinator"] == "pi"
    tools = {a["id"]: a["tools"] for a in team["agents"]}
    assert "run_python" in tools["analyst"] and "web_search" in tools["writer"]
    assert "git_push" not in tools["writer"] and "delete_file" not in tools["analyst"]
    assert team["runtime"]["max_agent_steps"] == 40


def test_agents_command_does_not_require_llm(settings, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_settings", lambda team=None: settings)
    monkeypatch.setattr(cli, "build_platform", lambda **kwargs: pytest.fail("must not initialize the LLM"))

    cli.cmd_agents(SimpleNamespace(team="fund"))

    first_agent = settings.agents[0]
    assert f"- {first_agent.id} ({first_agent.role}):" in capsys.readouterr().out


@pytest.mark.parametrize("role,prompt,has,lacks", [
    ("Software Developer", "You build software.", ["run_tests", "delete_file"], ["git_push"]),
    ("Release Manager", "You manage versions and releases.", ["git_commit", "git_push"], ["delete_file"]),
    ("Test Engineer", "You test the product.", ["run_tests"], ["delete_file"]),
    ("Editor-in-Chief", "You own overall quality.", ["web_search", "run_python"], ["delete_file", "git_push"]),
    # any role, even one no rule knows, can calculate; risky tools stay rule-based
    ("Budget Planner", "You estimate costs.", ["run_python", "run_tests"], ["delete_file", "git_push"]),
    ("Wedding Planner", "You plan weddings.", ["run_python", "web_search"], ["delete_file", "git_commit"]),
])
def test_tool_rules(role, prompt, has, lacks):
    tools = tools_for(role, prompt)
    assert all(t in tools for t in has) and not any(t in tools for t in lacks)


def test_import_writes_loadable_team_and_refuses_overwrite(tmp_path):
    src = tmp_path / "01_role_initialization.md"
    src.write_text(ROLE_FILE)
    team, path = import_team(tmp_path, teams_dir=tmp_path / "teams")       # a folder works too
    data = yaml.safe_load(path.read_text())
    assert data["coordinator"] == "pi" and len(data["agents"]) == 3
    with pytest.raises(FileExistsError):
        import_team(src, teams_dir=tmp_path / "teams")
    import_team(src, teams_dir=tmp_path / "teams", force=True)


def test_llm_fallback_for_unusual_format():
    reply = json.dumps({"title": "Kitchen", "agents": [{"id": "Head Chef", "role": "Head Chef", "prompt": "Lead."},
                                                      {"id": "baker", "role": "Baker", "prompt": "Bake."}]})
    team = build_team("Our kitchen has a head chef and a baker.", llm=MockLLMClient([LLMResponse(content=reply)]))
    assert [a["id"] for a in team["agents"]] == ["head_chef", "baker"] and team["coordinator"] == "head_chef"


def test_scenario_metrics_rates_and_agent_time():
    runs = [
        {"kind": "team", "success": True, "subtasks_total": 4, "subtasks_succeeded": 4, "duration_s": 300,
         "agent_time_s": 240, "human_wait_s": 60, "retries": 1, "started": 100},
        {"kind": "team", "success": False, "subtasks_total": 3, "subtasks_succeeded": 2, "duration_s": 100,
         "agent_time_s": 100, "human_wait_s": 0, "started": 500},
        {"kind": "dm", "success": True, "subtasks_total": 1, "subtasks_succeeded": 1, "duration_s": 5, "started": 900},
    ]
    msgs = [{"kind": "question"}, {"kind": "approval_request"}, {"kind": "approval_request"}]
    m = scenario_metrics(runs, msgs, {})
    assert m["tasks"] == 2 and m["goal_completion_rate"] == 50.0
    assert m["subtask_completion_rate"] == round(100 * 6 / 7, 1)
    assert m["time_wall_s"]["total"] == 400 and m["time_agent_s"]["total"] == 340 and m["human_wait_s"] == 60
    assert m["questions_to_human"] == 1 and m["approvals_requested"] == 2 and m["dms"] == 1
    assert "**50.0%** (1/2)" in scenario_report_markdown("T", m, runs)
    crashed_success = scenario_metrics([{"kind": "team", "success": True, "crashed": True}])
    assert crashed_success["goal_completion_rate"] == 0.0


def _settings(tmp_path, cfg):
    s = load_settings(config_dir=cfg, team="software")
    s.runtime.root_dir = str(tmp_path / "runtime")
    s.llm.provider = "mock"
    s.human.approve_plans = False
    s.orchestration.negotiate = False
    return s


def test_team_goal_is_logged_then_exported_and_reset(tmp_path, team_cfg):
    plan = json.dumps({"needs_clarification": None,
                       "subtasks": [{"id": "s1", "goal": "write a.md", "assignee": "dev", "depends_on": []}]})

    def script(messages, tools):
        if tools is None:     # planner / reflection / synthesis calls
            text = messages[0]["content"]
            return LLMResponse(content=plan if "planner" in text else '{"summary": "ok", "lesson": "l", "tags": []}')
        from mas_platform.llm import ToolCall
        return LLMResponse(content="", tool_calls=[ToolCall(id="f", name="finish", arguments={"answer": "done"})])

    s = _settings(tmp_path, team_cfg)
    p = build_platform(s, llm=MockLLMClient(script), human=AutoHuman())
    report = p.controller.run_goal("Build it")
    runs = read_runs(runs_path(s.runtime_path))
    assert len(runs) == 1 and runs[0]["kind"] == "team" and runs[0]["success"] == report.success
    assert runs[0]["subtasks_total"] == 1 and "agent_time_s" in runs[0]
    m, md = team_metrics(s)
    assert m["tasks"] == 1 and "Task completion rate" in md
    folder, _ = export_team(s)
    assert (folder / "metrics.md").exists() and json.loads((folder / "metrics.json").read_text())["tasks"] == 1

    (p.sandbox.workspace("dev") / "a.md").write_text("x")
    mem = s.runtime_path / "agents" / "dev" / "memory.jsonl"
    archive = reset_team(s)
    assert not runs_path(s.runtime_path).exists() and not (p.sandbox.workspace("dev") / "a.md").exists()
    assert (archive / "logs" / "runs.jsonl").exists()
    assert mem.exists() or not (archive / "agents" / "dev" / "memory.jsonl").exists()   # memory kept
