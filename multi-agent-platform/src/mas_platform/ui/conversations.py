"""Persistent chat index; existing team data stays in place as the legacy conversation."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

LEGACY = "legacy"


class ConversationStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.path = self.root / "conversations" / "index.json"
        self._lock = threading.RLock()
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._items = {row["id"]: row for row in data["conversations"]}
        else:
            now = time.time()
            first, last = None, now
            log = self.root / "logs" / "messages.jsonl"
            if log.exists():
                last = log.stat().st_mtime
                for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                    try:
                        message = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(message, dict):
                        continue
                    if message.get("sender") == "human" and message.get("content") and first is None:
                        first = message
                    if isinstance(message.get("ts"), (int, float)):
                        last = max(last, message["ts"])
            self._items = {LEGACY: {
                "id": LEGACY, "title": self._title(first["content"]) if first else "New chat",
                "titled": bool(first), "created_at": first.get("ts", now) if first else now,
                "updated_at": last,
            }}
            self._save()

    @staticmethod
    def _title(text: str) -> str:
        text = " ".join(str(text).split())
        return text[:60] + ("…" if len(text) > 60 else "")

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".index-{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps({"conversations": list(self._items.values())},
                                            ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def all(self) -> list[dict]:
        with self._lock:
            return [dict(row) for row in sorted(self._items.values(),
                                                key=lambda row: row["updated_at"], reverse=True)]

    def resolve(self, conversation_id: str | None) -> str:
        with self._lock:
            return conversation_id if conversation_id in self._items else self.all()[0]["id"]

    def runtime(self, conversation_id: str) -> Path:
        with self._lock:
            if conversation_id not in self._items:
                raise ValueError("Unknown conversation")
            if conversation_id != LEGACY and not (
                    conversation_id.startswith("chat_") and len(conversation_id) == 37
                    and all(c in "0123456789abcdef" for c in conversation_id[5:])):
                raise ValueError("Invalid conversation ID")
            root = self.root if conversation_id == LEGACY else self.path.parent / conversation_id
            if root.is_symlink() or (conversation_id != LEGACY and root.resolve().parent != self.path.parent.resolve()):
                raise ValueError("Invalid conversation directory")
            return root

    def create(self) -> str:
        with self._lock:
            conversation_id = "chat_" + uuid.uuid4().hex
            now = time.time()
            self._items[conversation_id] = {"id": conversation_id, "title": "New chat", "titled": False,
                                            "created_at": now, "updated_at": now}
            self._save()
            return conversation_id

    def touch(self, conversation_id: str, text: str | None = None) -> None:
        with self._lock:
            row = self._items[conversation_id]
            if text and not row["titled"]:
                row["title"], row["titled"] = self._title(text), True
            row["updated_at"] = time.time()
            self._save()
