"""Selects a few past episodes to show an agent before it starts work."""

from __future__ import annotations

import re

from mas_platform.core.schemas import Episode


def select_episodes(episodes: list[Episode], query: str, k: int = 3) -> list[Episode]:
    if not episodes or k <= 0:
        return []
    words = {word for word in re.findall(r"[a-z0-9]+", query.lower()) if len(word) > 3}

    def score(episode: Episode) -> int:
        text = f"{episode.instruction} {episode.summary}".lower()
        return sum(1 for word in words if word in text)

    if words:
        ranked = sorted(episodes, key=score, reverse=True)
        if score(ranked[0]) > 0:
            return ranked[:k]
    return episodes[-k:]
