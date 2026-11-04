"""Computes and stores task completion rate and elapsed execution time."""

from __future__ import annotations

import json
from pathlib import Path

from mas_platform.core.schemas import RunRecord, clip


class MetricsLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, record: RunRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(record.model_dump_json() + "\n")


def summarize(records: list[RunRecord]) -> dict:
    if not records:
        return {
            "tasks": 0,
            "goals_completed": 0,
            "goal_completion_rate": 0.0,
            "subtasks_total": 0,
            "subtasks_completed": 0,
            "subtask_completion_rate": 0.0,
            "fatal_crashes": 0,
            "mean_elapsed_s": 0.0,
            "runs": [],
        }
    goals = sum(1 for record in records if record.goal_succeeded and not record.fatal_error)
    fatal = sum(1 for record in records if record.fatal_error)
    sub_total = sum(len(record.subtasks) for record in records)
    sub_ok = sum(1 for record in records for item in record.subtasks if item.success)
    elapsed = [record.elapsed_s for record in records]
    return {
        "tasks": len(records),
        "goals_completed": goals,
        "goal_completion_rate": goals / len(records),
        "subtasks_total": sub_total,
        "subtasks_completed": sub_ok,
        "subtask_completion_rate": (sub_ok / sub_total) if sub_total else 0.0,
        "fatal_crashes": fatal,
        "mean_elapsed_s": sum(elapsed) / len(elapsed),
        "runs": [
            {
                "task_id": record.task_id,
                "goal_succeeded": record.goal_succeeded,
                "elapsed_s": round(record.elapsed_s, 3),
                "subtasks_completed": sum(1 for item in record.subtasks if item.success),
                "subtasks_total": len(record.subtasks),
                "fatal_error": record.fatal_error,
                "final_output": clip(record.final_output, 500),
            }
            for record in records
        ],
    }


def save_report(path: Path, summary: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return path
