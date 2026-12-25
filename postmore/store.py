"""What the bot remembers about each chat, kept in one JSON file on disk."""

from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self._path = path
        self._lock = threading.Lock()
        self._chats: dict[str, dict] = {}
        if path.exists():
            self._chats = json.loads(path.read_text(encoding="utf-8")).get("chats", {})

    def chat(self, chat_id) -> dict:
        """The saved record for a chat. Change it, then call save()."""
        with self._lock:
            return self._chats.setdefault(str(chat_id), {})

    def chats(self) -> dict[str, dict]:
        with self._lock:
            return dict(self._chats)

    def save(self) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"chats": self._chats}, ensure_ascii=False, indent=1), encoding="utf-8")
            temporary.replace(self._path)


def use_one(chat: dict, today: date, limit: int) -> bool:
    """Count one request for today. Returns False when the chat has reached its daily limit."""
    key = today.isoformat()
    used = chat.get("uses", {}).get(key, 0)
    if used >= limit:
        return False
    chat["uses"] = {key: used + 1}
    return True


def record_post(chat: dict, today: date) -> int:
    """Mark that the chat posted today and return its streak in days."""
    last = chat.get("last_post_day")
    if last == today.isoformat():
        return chat.get("streak", 1)
    yesterday = (today - timedelta(days=1)).isoformat()
    chat["streak"] = chat.get("streak", 0) + 1 if last == yesterday else 1
    chat["last_post_day"] = today.isoformat()
    return chat["streak"]
