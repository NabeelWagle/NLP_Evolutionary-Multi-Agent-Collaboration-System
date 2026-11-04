"""Event log for group chat, private messages, task updates, and approval signals."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Event(BaseModel):
    ts: str
    channel: str
    sender: str
    kind: str
    content: str
    task_id: str | None = None


class EventLog:
    """Append-only JSONL transcript. Channels are `group` or `dm:<agent id>`."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def write(
        self,
        *,
        channel: str,
        sender: str,
        kind: str,
        content: str,
        task_id: str | None = None,
    ) -> Event:
        event = Event(
            ts=utc_now(),
            channel=channel,
            sender=sender,
            kind=kind,
            content=content,
            task_id=task_id,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(event.model_dump_json() + "\n")
        return event

    def read(self, channel: str | None = None) -> list[Event]:
        if not self.path.exists():
            return []
        events: list[Event] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
                event = Event.model_validate(payload)
            except (json.JSONDecodeError, ValueError):
                continue
            if channel is None or event.channel == channel:
                events.append(event)
        return events
