"""Where an agent's memory lives, and lessons taken from the human's corrections.

Memory scope (settings.memory.scope):
    chat  - one memory per agent per conversation:  <chat runtime>/agents/<id>/memory.jsonl
    team  - shared by all conversations of a team:   <team runtime>/agents/<id>/memory.jsonl
    role  - shared by every team that has a role with this agent id, across teams and conversations:
            <runtime>/memory/roles/<id>/memory.jsonl
            (e.g. every newsroom fact_checker learns from every newsroom task: mid-term set, final test, ...)

Workspaces, chat history and run logs stay per conversation in every scope; only lessons are shared.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Iterable

from .store import JsonMemoryStore, MemoryRecord

SCOPES = ("chat", "team", "role")


def _base_runtime(agents_root: Path) -> Path:
    """The top runtime folder: the parent of runtime/teams/, or the folder holding agents/ (general team)."""
    agents_root = Path(agents_root).resolve()
    for parent in agents_root.parents:
        if parent.name == "teams":
            return parent.parent
    return agents_root.parent


def _team_runtime(agents_root: Path) -> Path:
    """The team's runtime folder: the parent of conversations/, or the folder holding agents/."""
    agents_root = Path(agents_root).resolve()
    for parent in agents_root.parents:
        if parent.name == "conversations":
            return parent.parent
    return agents_root.parent


def memory_file(scope: str, agents_root: Path, agent_id: str) -> Path:
    """Path of an agent's memory.jsonl for the given scope. `agents_root` is the sandbox's agents/ folder."""
    agents_root = Path(agents_root)
    if scope == "role":
        return _base_runtime(agents_root) / "memory" / "roles" / agent_id / "memory.jsonl"
    if scope == "team":
        return _team_runtime(agents_root) / "agents" / agent_id / "memory.jsonl"
    return agents_root / agent_id / "memory.jsonl"


def origin(agents_root: Path) -> dict[str, str]:
    """Which team and conversation a lesson was learned in (for provenance across shared memory)."""
    parts = Path(agents_root).resolve().parts
    out: dict[str, str] = {}
    if "teams" in parts:
        i = len(parts) - 1 - parts[::-1].index("teams")
        if i + 1 < len(parts):
            out["team"] = parts[i + 1]
    else:
        out["team"] = "general"
    if "conversations" in parts:
        i = len(parts) - 1 - parts[::-1].index("conversations")
        if i + 1 < len(parts):
            out["chat"] = parts[i + 1]
    return out


_CORRECTION = re.compile(
    r"\b(revise|revision|fix|correct|correction|wrong|incorrect|inaccurate|mistake|missing|instead of|"
    r"do not (say|use|claim)|don't (say|use|claim)|should not|must not|not in the sources?|do(es)? not appear|"
    r"before publishing|please change|change (it|this|the))\b", re.IGNORECASE)


def looks_like_correction(text: str) -> bool:
    """A follow-up message that corrects delivered work ("Please revise ...", "... is wrong", "do not say ...")."""
    return bool(_CORRECTION.search(text or ""))


def record_human_feedback(stores: Iterable[JsonMemoryStore], feedback: str, about: str, kind: str,
                          meta: dict[str, Any] | None = None) -> int:
    """Store the human's correction as a lesson (marked as a failure, so it is preferred in recall).

    kind: "plan" (feedback on a rejected plan) or "revision" (a correction of delivered work).
    Returns the number of stores written."""
    feedback = " ".join((feedback or "").split())
    if len(feedback) < 12:
        return 0
    what = "rejected the plan" if kind == "plan" else "corrected the delivered work"
    lesson = f"The human {what} and asked: {feedback[:700]}"
    n = 0
    for store in stores:
        record = MemoryRecord(
            agent_id=store.agent_id, task_goal=about[:500], success=False,
            summary=f"Human feedback ({kind}) on: {about[:200]}",
            lesson=lesson, tags=["human-feedback", kind],
            metadata={**(meta or {}), "human_feedback": kind,
                      "sources": [{"run_id": (meta or {}).get("run_id"), "task_id": None, "ts": time.time()}]},
        )
        store.add(record)
        n += 1
    return n
