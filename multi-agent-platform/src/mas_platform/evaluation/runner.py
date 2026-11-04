"""Runs a directory of JSON tasks and writes the metrics report."""

from __future__ import annotations

import json
from pathlib import Path

from mas_platform.core.schemas import RunRecord, TaskSpec
from mas_platform.evaluation.metrics import save_report, summarize
from mas_platform.orchestration.controller import Controller


def load_tasks(directory: Path) -> list[TaskSpec]:
    if not directory.is_dir():
        raise FileNotFoundError(f"Task directory not found: {directory}")
    tasks: list[TaskSpec] = []
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "id" not in data:
            data["id"] = path.stem
        tasks.append(TaskSpec.model_validate(data))
    return tasks


def run_suite(controller: Controller, tasks: list[TaskSpec], report_path: Path) -> dict:
    records: list[RunRecord] = []
    for task in tasks:
        records.append(controller.run_task(task))
    summary = summarize(records)
    save_report(report_path, summary)
    return summary
