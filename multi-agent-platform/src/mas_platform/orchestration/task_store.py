"""Keeps task/sub-task state and checkpoints it to runtime/checkpoints/<run_id>.json."""
from __future__ import annotations

import json
from pathlib import Path

from ..core.schemas import Task, TaskStatus


class TaskStore:
    def __init__(self, run_id: str, checkpoint_dir: Path):
        self.run_id = run_id
        self.path = Path(checkpoint_dir) / f"{run_id}.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.tasks: dict[str, Task] = {}

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        self.save()
        return task

    def update(self, task: Task) -> None:
        self.tasks[task.id] = task
        self.save()

    def get(self, task_id: str) -> Task:
        return self.tasks[task_id]

    def children(self, parent_id: str) -> list[Task]:
        return [t for t in self.tasks.values() if t.parent_id == parent_id]

    def by_status(self, status: TaskStatus) -> list[Task]:
        return [t for t in self.tasks.values() if t.status == status]

    def save(self) -> None:
        self.path.write_text(json.dumps({k: v.model_dump(mode="json") for k, v in self.tasks.items()}, indent=2))
