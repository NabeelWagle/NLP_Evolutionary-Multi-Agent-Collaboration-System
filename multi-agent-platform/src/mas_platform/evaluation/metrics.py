"""Computes and reports the course metrics: task completion rate and execution time (+ extras).

Input: list of per-task result dicts produced by runner.run_suite.
"""
from __future__ import annotations

import statistics
from typing import Any


def _pct(a: float, b: float) -> float:
    return round(100.0 * a / b, 1) if b else 0.0


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(results)
    passed = sum(bool(r.get("passed")) and not bool(r.get("crashed")) for r in results)
    crashed = sum(1 for r in results if r.get("crashed"))
    sub_total = sum(r.get("subtasks_total", 0) for r in results)
    sub_ok = sum(r.get("subtasks_succeeded", 0) for r in results)
    times = [r["duration_s"] for r in results]
    checks_total = sum(len(r.get("checks", [])) for r in results)
    checks_ok = sum(sum(c["passed"] for c in r.get("checks", [])) for r in results)
    by_cat: dict[str, list[bool]] = {}
    for r in results:
        by_cat.setdefault(r.get("category", "general"), []).append(
            bool(r.get("passed")) and not bool(r.get("crashed")))
    return {
        "tasks": n,
        "goal_completion_rate": _pct(passed, n),
        "subtask_completion_rate": _pct(sub_ok, sub_total),
        "check_pass_rate": _pct(checks_ok, checks_total),
        "crash_rate": _pct(crashed, n),
        "time_total_s": round(sum(times), 1),
        "time_mean_s": round(statistics.mean(times), 1) if times else 0.0,
        "time_median_s": round(statistics.median(times), 1) if times else 0.0,
        "time_p90_s": round(percentile(times, 0.9), 1),
        "llm_calls": sum(r.get("llm_calls", 0) for r in results),
        "tokens": sum(r.get("tokens", 0) for r in results),
        "retries": sum(r.get("retries", 0) for r in results),
        "replans": sum(1 for r in results if r.get("replanned")),
        "by_category": {k: _pct(sum(v), len(v)) for k, v in sorted(by_cat.items())},
    }


def report_markdown(title: str, metrics: dict[str, Any], results: list[dict[str, Any]],
                    memory_before: dict[str, Any], memory_after: dict[str, Any], config: dict[str, Any]) -> str:
    m = metrics
    goals_succeeded = sum(bool(r.get("passed")) and not bool(r.get("crashed")) for r in results)
    subtask_counts = ""
    if "subtasks_succeeded" in m and "subtasks_total" in m:
        subtask_counts = f" ({m['subtasks_succeeded']}/{m['subtasks_total']})"
    lines = [
        f"# {title}", "",
        f"Config: {', '.join(f'{k}={v}' for k, v in config.items())}", "",
        "## Core metrics", "",
        "| Metric | Value |", "|---|---|",
        f"| Goal completion rate | **{m['goal_completion_rate']}%** ({goals_succeeded}/{m['tasks']}) |",
        f"| Sub-task completion rate | {m['subtask_completion_rate']}%{subtask_counts} |",
        f"| Check pass rate | {m['check_pass_rate']}% |",
        f"| Crash rate | {m['crash_rate']}% |",
        f"| Execution time total / mean / median / p90 | {m['time_total_s']}s / {m['time_mean_s']}s / {m['time_median_s']}s / {m['time_p90_s']}s |",
        f"| LLM calls / tokens | {m['llm_calls']} / {m['tokens']} |",
        f"| Retries / re-plans | {m['retries']} / {m['replans']} |",
        "", "## By category", "", "| Category | Completion |", "|---|---|",
    ]
    lines += [f"| {k} | {v}% |" for k, v in m["by_category"].items()]
    lines += ["", "## Per task", "", "| id | category | pass | time (s) | sub-tasks | failed checks |", "|---|---|---|---|---|---|"]
    for r in results:
        failed = "; ".join(f"{c['type']}: {c['detail']}" for c in r.get("checks", []) if not c["passed"])
        if r.get("crashed"):
            failed = f"CRASH: {r.get('error', '')}"
        completed = bool(r.get("passed")) and not bool(r.get("crashed"))
        lines.append(f"| {r['id']} | {r.get('category', '')} | {'✅' if completed else '❌'} | {r['duration_s']:.1f} | "
                     f"{r.get('subtasks_succeeded', 0)}/{r.get('subtasks_total', 0)} | {failed.replace('|', '/')[:200]} |")
    lines += ["", "## Memory evolution", "", "| Agent | lessons before | lessons after | avg usefulness after |", "|---|---|---|---|"]
    for agent in sorted(set(memory_before) | set(memory_after)):
        b, a = memory_before.get(agent, {}), memory_after.get(agent, {})
        lines.append(f"| {agent} | {b.get('lessons', 0)} | {a.get('lessons', 0)} | {a.get('avg_usefulness')} |")
    failures = [r for r in results if not r["passed"]]
    if failures:
        lines += ["", "## Failure modes (auto-extracted)", ""]
        for r in failures:
            lines.append(f"- **{r['id']}**: {(r.get('error') or r.get('answer', ''))[:200].replace(chr(10), ' ')}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------------------
# Scenario runs (test cases run through the UI/CLI): computed from runtime/.../logs/runs.jsonl
# ---------------------------------------------------------------------------------------------------------

def _times(values: list[float]) -> dict[str, float]:
    return {"total": round(sum(values), 1), "mean": round(statistics.mean(values), 1) if values else 0.0,
            "median": round(statistics.median(values), 1) if values else 0.0,
            "p90": round(percentile(values, 0.9), 1)}


def scenario_metrics(runs: list[dict[str, Any]], messages: list[dict[str, Any]] | None = None,
                     memory: dict[str, list[Any]] | None = None) -> dict[str, Any]:
    """Task Completion Rate + Execution Time for the requests a team handled.
    Tasks = team goals and @agent requests (and crashes); private DMs are counted separately."""
    tasks = [r for r in runs if r.get("kind") != "dm"]
    dms = [r for r in runs if r.get("kind") == "dm"]
    n = len(tasks)
    sub_total = sum(r.get("subtasks_total", 0) for r in tasks)
    sub_ok = sum(r.get("subtasks_succeeded", 0) for r in tasks)
    msgs = messages or []
    first = min((r.get("started", 0) for r in runs), default=0)
    mem = {}
    for agent, records in (memory or {}).items():
        before = [m for m in records if getattr(m, "ts", 0) < first]
        mem[agent] = {"before": len(before), "after": len(records), "learned": len(records) - len(before),
                      "from_success": sum(1 for m in records if m.success),
                      "from_failure": sum(1 for m in records if not m.success),
                      "times_used": sum(m.uses for m in records),
                      "avg_usefulness": round(statistics.mean(m.usefulness for m in records), 2) if records else None}
    return {
        "tasks": n,
        "goal_completion_rate": _pct(sum(bool(r.get("success")) and not bool(r.get("crashed")) for r in tasks), n),
        "goals_succeeded": sum(bool(r.get("success")) and not bool(r.get("crashed")) for r in tasks),
        "subtask_completion_rate": _pct(sub_ok, sub_total),
        "subtasks": f"{sub_ok}/{sub_total}",
        "crash_rate": _pct(sum(bool(r.get("crashed")) for r in tasks), n),
        "time_wall_s": _times([r.get("duration_s", 0.0) for r in tasks]),
        "time_agent_s": _times([r.get("agent_time_s", r.get("duration_s", 0.0)) for r in tasks]),
        "human_wait_s": round(sum(r.get("human_wait_s", 0.0) for r in tasks), 1),
        "llm_calls": sum(r.get("llm_calls", 0) for r in runs),
        "tokens": sum(r.get("tokens", 0) for r in runs),
        "retries": sum(r.get("retries", 0) for r in tasks),
        "replans": sum(1 for r in tasks if r.get("replanned")),
        "questions_to_human": sum(1 for m in msgs if m.get("kind") == "question"),
        "approvals_requested": sum(1 for m in msgs if m.get("kind") == "approval_request"),
        "dms": len(dms),
        "memory": mem,
    }


def scenario_report_markdown(title: str, m: dict[str, Any], runs: list[dict[str, Any]]) -> str:
    w, a = m["time_wall_s"], m["time_agent_s"]
    lines = [
        f"# Metrics: {title}", "",
        "| Metric | Value |", "|---|---|",
        f"| Task completion rate (goals) | **{m['goal_completion_rate']}%** ({m['goals_succeeded']}/{m['tasks']}) |",
        f"| Sub-task completion rate | {m['subtask_completion_rate']}% ({m['subtasks']}) |",
        f"| Crash rate | {m['crash_rate']}% |",
        f"| Execution time, wall clock (total / mean / median / p90) | {w['total']}s / {w['mean']}s / {w['median']}s / {w['p90']}s |",
        f"| Execution time, agents only (without waiting for the human) | {a['total']}s / {a['mean']}s / {a['median']}s / {a['p90']}s |",
        f"| Time waiting for the human | {m['human_wait_s']}s |",
        f"| Questions to the human / approvals requested | {m['questions_to_human']} / {m['approvals_requested']} |",
        f"| Retries / re-plans | {m['retries']} / {m['replans']} |",
        f"| LLM calls / tokens | {m['llm_calls']} / {m['tokens']} |",
        f"| Private DMs (not counted as tasks) | {m['dms']} |",
        "", "## Per request", "",
        "| # | type | request | result | sub-tasks | time (s) | agents (s) | waiting (s) |", "|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(runs, 1):
        goal = " ".join(str(r.get("goal", "")).split())[:90].replace("|", "/")
        res = "crash" if r.get("crashed") else ("✅" if r.get("success") else "❌")
        lines.append(f"| {i} | {r.get('kind')} | {goal} | {res} | {r.get('subtasks_succeeded', 0)}/{r.get('subtasks_total', 0)} "
                     f"| {r.get('duration_s', 0):.0f} | {r.get('agent_time_s', r.get('duration_s', 0)):.0f} | {r.get('human_wait_s', 0):.0f} |")
    lines += ["", "## Memory evolution", "",
              "| Agent | lessons before | lessons now | learned | from success / failure | times used | avg usefulness |",
              "|---|---|---|---|---|---|---|"]
    for agent, s in m["memory"].items():
        lines.append(f"| {agent} | {s['before']} | {s['after']} | {s['learned']} | {s['from_success']} / {s['from_failure']} "
                     f"| {s['times_used']} | {s['avg_usefulness'] if s['avg_usefulness'] is not None else '-'} |")
    return "\n".join(lines) + "\n"
