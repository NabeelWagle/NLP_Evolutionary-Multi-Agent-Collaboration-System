"""Retrieve relevant past experiences to inject into an agent's prompt before a task.

Baseline: keyword-overlap score + small recency bonus.
TODO(Member 4 - GU Tianyang): embedding similarity (DeepSeek has no embeddings endpoint, so use a local
model e.g. sentence-transformers, or TF-IDF from scikit-learn), weight failures vs successes,
and boost lessons with a high usefulness score.
"""
from __future__ import annotations

import re

from .store import JsonMemoryStore, MemoryRecord

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2}


def retrieve(store: JsonMemoryStore, query: str, k: int = 5) -> list[MemoryRecord]:
    records = store.all()
    if not records:
        return []
    q = _tokens(query)
    scored = []
    n = len(records)
    for i, r in enumerate(records):
        overlap = len(q & _tokens(r.task_goal + " " + r.lesson + " " + " ".join(r.tags)))
        recency = i / max(n, 1) * 0.5
        scored.append((overlap + recency, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for s, r in scored[:k] if s > 0.5] or [r for _, r in scored[-min(k, 2):]]


def format_lessons(records: list[MemoryRecord]) -> str:
    if not records:
        return "(no relevant past experience yet)"
    lines = []
    for r in records:
        tag = "✅ success" if r.success else "❌ failure"
        lines.append(f"- [{tag}] task: {r.task_goal[:120]} → lesson: {r.lesson}")
    return "\n".join(lines)
