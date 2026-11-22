"""Complete test_cases harness discovery and scenario execution."""
from __future__ import annotations

import json

from mas_platform.evaluation.test_cases import discover, run_scenario
from mas_platform.llm import LLMResponse, MockLLMClient, ToolCall


ROLE_FILE = """# Scenario 9: Tiny Team

| Agent ID | Role |
|---|---|
| `lead` | Technical Lead |
| `dev` | Software Developer |

## Technical Lead (lead)
```text
You coordinate delivery.
```

## Software Developer (dev)
```text
You build working software.
```
"""


def test_discover_excludes_course_original(tmp_path):
    general = tmp_path / "0_general_team"
    general.mkdir()
    (general / "dev.jsonl").write_text("{}\n")
    scenario = tmp_path / "1_team"
    scenario.mkdir()
    (scenario / "01_role_initialization.md").write_text(ROLE_FILE)
    (scenario / "02_task_1.md").write_text("```text\ndo it\n```")
    duplicate = tmp_path / "course_original" / "scenario"
    duplicate.mkdir(parents=True)
    (duplicate / "01_role_initialization.md").write_text(ROLE_FILE)
    (duplicate / "02_task_1.md").write_text("```text\ndo it\n```")

    jsonl, scenarios = discover(tmp_path)

    assert jsonl == [general / "dev.jsonl"]
    assert scenarios == [scenario]


def test_run_scenario_records_completion_and_time(tmp_path):
    scenario = tmp_path / "1_team"
    scenario.mkdir()
    (scenario / "01_role_initialization.md").write_text(ROLE_FILE)
    (scenario / "02_task_1.md").write_text("# Task\n```text\nCreate the requested output.\n```")
    plan = {"needs_clarification": None, "subtasks": [
        {"id": "s1", "goal": "finish it", "assignee": "dev", "depends_on": []}
    ]}

    def script(messages, tools):
        prompt = messages[0]["content"]
        if tools is None:
            if "You are the planner" in prompt:
                return LLMResponse(content=json.dumps(plan))
            return LLMResponse(content='{"summary":"done","lesson":"verify output","tags":[]}')
        return LLMResponse(content="", tool_calls=[
            ToolCall(id="finish", name="finish", arguments={"answer": "completed", "success": True})
        ])

    results = run_scenario(scenario, tmp_path / "runtime", llm=MockLLMClient(script), verbose=False)

    assert len(results) == 1
    assert results[0]["passed"] is True and results[0]["crashed"] is False
    assert results[0]["subtasks_succeeded"] == results[0]["subtasks_total"] == 1
    assert results[0]["duration_s"] >= 0
