"""Per-agent JSONL memory. One file per agent, appended after every subtask."""

from __future__ import annotations

import json
from pathlib import Path

from mas_platform.core.schemas import Episode


class JsonMemory:
    def __init__(self, path: Path) -> None:
        self.path = path

    def add(self, episode: Episode) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(episode.model_dump_json() + "\n")

    def all(self) -> list[Episode]:
        if not self.path.exists():
            return []
        episodes: list[Episode] = []
        lines = self.path.read_text(encoding="utf-8").splitlines()[-200:]
        for line in lines:
            if not line.strip():
                continue
            try:
                episodes.append(Episode.model_validate(json.loads(line)))
            except (json.JSONDecodeError, ValueError):
                continue
        return episodes
