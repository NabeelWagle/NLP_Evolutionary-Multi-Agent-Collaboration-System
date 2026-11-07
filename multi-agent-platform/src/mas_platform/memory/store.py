"""Per-agent memory store (one store per agent, kept in that agent's own folder).

Interface used by the agent runtime (DO NOT change without telling the team):
    store.add(MemoryRecord)                     -> None
    store.all()                                 -> list[MemoryRecord]
and by memory/retrieval.py:
    retrieve(store, query, k)                   -> list[MemoryRecord]

Baseline: append-only JSONL file at runtime/agents/<id>/memory.jsonl.
TODO(Member 4 - GU Tianyang): optional vector index (e.g. chromadb / FAISS / numpy embeddings) behind the
same interface; dedupe/merge similar lessons; track how often each lesson helped (usefulness score).
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class MemoryRecord(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:10])
    agent_id: str
    task_goal: str
    success: bool
    summary: str                 # what happened
    lesson: str                  # reusable insight for next time ("do X", "avoid Y")
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    ts: float = Field(default_factory=time.time)
    uses: int = 0                # times injected into a prompt
    helped: int = 0              # times the task succeeded while this lesson was in context
    seen: int = 1

    @property
    def usefulness(self) -> float:
        return (self.helped + 1) / (self.uses + 2)


class JsonMemoryStore:
    def __init__(self, agent_id: str, path: Path, consolidate_every: int = 10):
        self.agent_id = agent_id
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def add(self, record: MemoryRecord) -> None:
        with self.path.open("a") as f:
            f.write(record.model_dump_json() + "\n")

    def all(self) -> list[MemoryRecord]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text().splitlines():
            if line.strip():
                try:
                    out.append(MemoryRecord.model_validate(json.loads(line)))
                except Exception:
                    continue
        return out

    def __len__(self) -> int:
        return len(self.all())

    def mark_used(self, ids: list[str], success: bool) -> None:
        """TODO(Member 4 - GU Tianyang): update uses/helped counters (evolution signal)."""
        return None

    def consolidate(self, records=None):
        """TODO(Member 4 - GU Tianyang): write playbook.md with the best lessons."""
        return None

    def stats(self) -> dict[str, Any]:
        return {"lessons": len(self.all())}
