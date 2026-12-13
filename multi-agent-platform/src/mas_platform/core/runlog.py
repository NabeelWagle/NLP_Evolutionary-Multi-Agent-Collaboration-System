"""Run log: one JSON line per human request (team goal, @agent request or DM) in runtime/.../logs/runs.jsonl.

This is what the metrics for scenario runs are computed from (Task Completion Rate, Execution Time):
    start = run_clock(human, llm) ... append_run(path, {..., **stop_clock(start, human, llm)})
Time spent waiting for the human (questions, approvals) is measured separately, so reports can show both
the wall-clock time and the agents' own working time.
"""
from __future__ import annotations

import json
import threading
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any

_lock = threading.Lock()
active_task: ContextVar[tuple[str, str] | None] = ContextVar("mas_active_task", default=None)


def runs_path(runtime_root: Path) -> Path:
    return Path(runtime_root) / "logs" / "runs.jsonl"


def _usage(llm: Any) -> tuple[int, int]:
    u = getattr(llm, "usage", None)
    if u is None:
        return 0, 0
    return int(getattr(u, "calls", 0)), int(getattr(u, "prompt_tokens", 0)) + int(getattr(u, "completion_tokens", 0))


def run_clock(human: Any, llm: Any) -> dict[str, float]:
    calls, tokens = _usage(llm)
    return {"t0": time.time(), "wait0": float(getattr(human, "wait_s", 0.0) or 0.0), "calls0": calls, "tokens0": tokens}


def stop_clock(start: dict[str, float], human: Any, llm: Any) -> dict[str, Any]:
    now = time.time()
    duration = now - start["t0"]
    waited = max(0.0, float(getattr(human, "wait_s", 0.0) or 0.0) - start["wait0"])
    calls, tokens = _usage(llm)
    return {"started": start["t0"], "finished": now, "duration_s": round(duration, 2),
            "human_wait_s": round(min(waited, duration), 2), "agent_time_s": round(max(0.0, duration - waited), 2),
            "llm_calls": calls - int(start["calls0"]), "tokens": tokens - int(start["tokens0"])}


def append_run(path: Path, record: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def read_runs(path: Path) -> list[dict[str, Any]]:
    path = Path(path)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def record_single(runtime_root: Path, kind: str, agent_id: str, goal: str, out: Any, clock: dict[str, float],
                  human: Any, llm: Any) -> None:
    """Log a request handled by one agent (an @agent request in the group, or a DM)."""
    append_run(runs_path(runtime_root), {
        "run_id": getattr(out, "task_id", ""), "kind": kind, "agent": agent_id, "goal": goal[:500],
        "success": bool(getattr(out, "success", False)), "subtasks_total": 1,
        "subtasks_succeeded": int(bool(getattr(out, "success", False))), "retries": 0, "replanned": False,
        "error": getattr(out, "error", None), "crashed": False, **stop_clock(clock, human, llm)})
