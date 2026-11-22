"""Run the complete course ``test_cases`` dataset and aggregate the core metrics.

The dataset contains JSONL suites with checks and scenario folders containing a
role file plus ordered Markdown tasks. Scenario tasks share one platform instance
so later tasks can build on earlier work. Fatal failures are recorded and the
remaining evaluation continues.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from ..app import build_platform
from ..settings import AgentSpec, PROJECT_ROOT, load_settings
from ..teams import build_team, read_team_source
from .metrics import compute_metrics, report_markdown
from .runner import run_suite


def _task_text(path: Path) -> str:
    """Return the supplied task from the first fenced block."""
    text = path.read_text(encoding="utf-8")
    block = re.search(r"```(?:text)?\s*\n(.*?)```", text, re.S | re.I)
    return (block.group(1) if block else text).strip()


def _canned_answer(folder: Path) -> str:
    """Use requester answers documented alongside each course scenario."""
    guide = folder / "how_to_run.md"
    if not guide.exists():
        return "No further information is available. Make reasonable assumptions, state them, and continue."
    text = guide.read_text(encoding="utf-8")
    quoted = [" ".join(x.split()) for x in re.findall(r'"([^\"]+)"', text, re.S)]
    if quoted:
        return " ".join(quoted)
    return "Use the requirements and examples in this guidance:\n" + text[:4000]


def discover(dataset: str | Path) -> tuple[list[Path], list[Path]]:
    """Discover active suites, excluding duplicated ``course_original`` files."""
    root = Path(dataset).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"test_cases dataset not found: {root}")
    jsonl = sorted(p for p in root.glob("*/*.jsonl") if "course_original" not in p.parts)
    scenarios = sorted(
        p.parent for p in root.glob("*/01_role_initialization.md")
        if "course_original" not in p.parts and sorted(p.parent.glob("[0-9][0-9]_task_*.md"))
    )
    return jsonl, scenarios


def _scenario_settings(folder: Path, runtime_root: Path, memory: bool):
    settings = load_settings()
    team = build_team(read_team_source(folder), name=folder.name)
    settings.team = team["name"]
    settings.team_title = team["title"]
    settings.coordinator = team["coordinator"]
    settings.agents = [AgentSpec.model_validate(a) for a in team["agents"]]
    settings.llm = settings.llm.model_copy(update=team.get("llm", {}))
    settings.runtime = settings.runtime.model_copy(update=team.get("runtime", {}))
    settings.sandbox = settings.sandbox.model_copy(update=team.get("sandbox", {}))
    settings.runtime.root_dir = str(runtime_root)
    settings.memory.enabled = memory
    return settings


def _crash_result(task_id: str, category: str, goal: str, started: float, error: Exception) -> dict[str, Any]:
    detail = f"{type(error).__name__}: {error}"
    return {
        "id": task_id, "category": category, "goal": goal, "passed": False, "crashed": True,
        "error": detail, "duration_s": round(time.time() - started, 2),
        "checks": [{"type": "success", "passed": False, "detail": detail}],
        "subtasks_total": 0, "subtasks_succeeded": 0, "retries": 0, "replanned": False,
        "llm_calls": 0, "tokens": 0, "answer": "", "run_id": None,
    }


def run_scenario(folder: str | Path, runtime_root: str | Path, memory: bool = True,
                 llm: Any = None, verbose: bool = True) -> list[dict[str, Any]]:
    """Run all ordered tasks for one role-based scenario using shared team state."""
    folder = Path(folder)
    task_files = sorted(folder.glob("[0-9][0-9]_task_*.md"))
    settings = _scenario_settings(folder, Path(runtime_root), memory)
    platform = build_platform(settings=settings, llm=llm, human_mode="auto_approve")
    platform.human.default_answer = _canned_answer(folder)
    results: list[dict[str, Any]] = []
    for path in task_files:
        goal = _task_text(path)
        task_id = f"{folder.name}/{path.stem}"
        if verbose:
            print(f"[test_cases] {task_id}")
        u0 = platform.llm.usage.as_dict()
        started = time.time()
        try:
            report = platform.controller.run_goal(goal)
            duration = time.time() - started
            u1 = platform.llm.usage.as_dict()
            crashed = bool(report.crashed)
            passed = bool(report.success) and not crashed
            result = {
                "id": task_id, "category": folder.name, "goal": goal, "passed": passed,
                "crashed": crashed, "error": report.error, "duration_s": round(duration, 2),
                "checks": [{"type": "success", "passed": passed,
                            "detail": "goal and all required sub-tasks completed" if passed
                                      else (report.error or "goal failed")}],
                "subtasks_total": report.subtasks_total, "subtasks_succeeded": report.subtasks_succeeded,
                "retries": report.retries, "replanned": report.replanned,
                "llm_calls": u1["llm_calls"] - u0["llm_calls"],
                "tokens": (u1["prompt_tokens"] + u1["completion_tokens"])
                          - (u0["prompt_tokens"] + u0["completion_tokens"]),
                "answer": (report.final_answer or "")[:2000], "run_id": report.run_id,
            }
        except Exception as exc:
            result = _crash_result(task_id, folder.name, goal, started, exc)
        results.append(result)
        if verbose:
            print(f"[test_cases]   -> {'PASS' if result['passed'] else 'FAIL'} in {result['duration_s']}s")
    return results


def run_test_cases(dataset: str | Path, memory: bool = True, verbose: bool = True,
                   out_dir: str | Path | None = None, llm: Any = None,
                   only_scenario: str | None = None) -> dict[str, Any]:
    """Run and report the complete normalized ``test_cases`` dataset."""
    dataset = Path(dataset).resolve()
    jsonl_suites, scenarios = discover(dataset)
    if only_scenario:
        jsonl_suites = [p for p in jsonl_suites if p.parent.name == only_scenario]
        scenarios = [p for p in scenarios if p.name == only_scenario]
    if not jsonl_suites and not scenarios:
        raise ValueError(f"No runnable test cases found in {dataset}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(out_dir) if out_dir else PROJECT_ROOT / "evaluation" / "results" / f"test_cases-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    evaluation_started = time.time()
    results: list[dict[str, Any]] = []
    suites: list[dict[str, Any]] = []

    for tasks_file in jsonl_suites:
        suite_out = out / "suites" / tasks_file.parent.name
        settings = load_settings()
        settings.runtime.root_dir = str(out / "runtime" / tasks_file.parent.name)
        summary = run_suite(tasks_file, memory=memory, verbose=verbose, out_dir=suite_out,
                            settings=settings, llm=llm)
        payload = json.loads(Path(summary["results"]).read_text(encoding="utf-8"))
        suite_results = payload["results"]
        results.extend(suite_results)
        suites.append({"name": tasks_file.parent.name, "kind": "jsonl", "tasks": len(suite_results)})

    for folder in scenarios:
        scenario_results = run_scenario(folder, out / "runtime" / folder.name,
                                        memory=memory, llm=llm, verbose=verbose)
        results.extend(scenario_results)
        suites.append({"name": folder.name, "kind": "scenario", "tasks": len(scenario_results)})
        scenario_dir = out / "suites" / folder.name
        scenario_dir.mkdir(parents=True, exist_ok=True)
        (scenario_dir / "results.json").write_text(
            json.dumps(scenario_results, indent=2, ensure_ascii=False), encoding="utf-8")

    metrics = compute_metrics(results)
    metrics["evaluation_wall_time_s"] = round(time.time() - evaluation_started, 1)
    metrics["goals_succeeded"] = sum(bool(r.get("passed")) and not bool(r.get("crashed")) for r in results)
    metrics["subtasks_succeeded"] = sum(int(r.get("subtasks_succeeded", 0)) for r in results)
    metrics["subtasks_total"] = sum(int(r.get("subtasks_total", 0)) for r in results)
    config = {"dataset": str(dataset), "memory": memory, "suites": len(suites)}
    payload = {"config": config, "suites": suites, "metrics": metrics, "results": results}
    (out / "results.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    report = report_markdown(f"test_cases evaluation — {stamp}", metrics, results, {}, {}, config)
    report += ("\n## Evaluation wall time\n\n"
               f"{metrics['evaluation_wall_time_s']}s including harness overhead. "
               f"Core task execution time is {metrics['time_total_s']}s.\n")
    (out / "report.md").write_text(report, encoding="utf-8")
    return {"metrics": metrics, "report": str(out / "report.md"),
            "results": str(out / "results.json"), "suites": suites}
