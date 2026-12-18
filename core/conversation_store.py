"""Persistent chat threads. Credentials are redacted before they touch disk."""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from core.transcript import redact_secrets

_MAX_THREADS = 40
_MAX_MESSAGES = 120
_MAX_TEXT = 4000
_lock = RLock()


def default_path() -> Path:
    from memory.memory_manager import get_base_dir
    return get_base_dir() / "memory" / "conversations.json"


def _preview(messages) -> str:
    if not isinstance(messages, list):
        return ""
    for item in reversed(messages):
        if isinstance(item, dict) and item.get("role") in {"user", "assistant"}:
            return " ".join(str(item.get("text") or "").split())[:90]
    return ""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _empty() -> dict:
    thread_id = uuid.uuid4().hex[:12]
    return {
        "active": thread_id,
        "threads": [{
            "id": thread_id,
            "title": "Conversación",
            "updated": _now(),
            "messages": [],
        }],
    }


class ConversationStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else default_path()

    def _read(self) -> dict:
        if not self.path.exists():
            return _empty()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return _empty()
        if not isinstance(data, dict) or not isinstance(data.get("threads"), list):
            return _empty()
        threads = [t for t in data["threads"] if isinstance(t, dict) and t.get("id")]
        if not threads:
            return _empty()
        active = str(data.get("active") or threads[0]["id"])
        if not any(t["id"] == active for t in threads):
            active = threads[0]["id"]
        return {"active": active, "threads": threads}

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = json.dumps(data, ensure_ascii=False, indent=2)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(blob, encoding="utf-8")
        os.replace(tmp, self.path)

    def _open(self) -> dict:
        if not self.path.exists():
            data = _empty()
            self._write(data)
            return data
        return self._read()

    def active_id(self) -> str:
        with _lock:
            return str(self._open()["active"])

    def threads(self) -> list[dict]:
        with _lock:
            data = self._open()
        rows = []
        for thread in data["threads"]:
            messages = thread.get("messages") or []
            rows.append({
                "id": thread["id"],
                "title": str(thread.get("title") or "Conversación"),
                "updated": str(thread.get("updated") or ""),
                "count": len(messages) if isinstance(messages, list) else 0,
                "preview": _preview(messages),
                "active": thread["id"] == data["active"],
            })
        rows.sort(key=lambda row: row["updated"], reverse=True)
        return rows

    def messages(self, thread_id: str | None = None) -> list[dict]:
        with _lock:
            data = self._open()
            wanted = thread_id or data["active"]
            thread = next((t for t in data["threads"] if t["id"] == wanted), None)
            if thread is None:
                return []
            out = []
            for item in thread.get("messages") or []:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "")
                if role not in {"user", "assistant", "action"}:
                    continue
                out.append({
                    "role": role,
                    "text": str(item.get("text") or ""),
                    "at": str(item.get("at") or ""),
                })
            return out

    def new_thread(self, title: str = "Conversación") -> str:
        with _lock:
            data = self._open()
            thread_id = uuid.uuid4().hex[:12]
            data["threads"].insert(0, {
                "id": thread_id,
                "title": (title or "Conversación").strip()[:80] or "Conversación",
                "updated": _now(),
                "messages": [],
            })
            data["threads"] = data["threads"][:_MAX_THREADS]
            data["active"] = thread_id
            self._write(data)
            return thread_id

    def activate(self, thread_id: str) -> bool:
        with _lock:
            data = self._open()
            if not any(t["id"] == thread_id for t in data["threads"]):
                return False
            data["active"] = thread_id
            self._write(data)
            return True

    def delete_thread(self, thread_id: str) -> bool:
        with _lock:
            data = self._open()
            remaining = [thread for thread in data["threads"] if thread["id"] != thread_id]
            if len(remaining) == len(data["threads"]):
                return False
            if not remaining:
                fresh = _empty()
                self._write(fresh)
                return True
            data["threads"] = remaining
            if data.get("active") == thread_id:
                data["active"] = remaining[0]["id"]
            self._write(data)
            return True

    def append(self, role: str, text: str, thread_id: str | None = None) -> dict | None:
        role = (role or "").strip()
        if role not in {"user", "assistant", "action"}:
            return None
        clean = redact_secrets(text or "").strip()
        if not clean:
            return None
        if len(clean) > _MAX_TEXT:
            clean = clean[:_MAX_TEXT - 1] + "…"
        with _lock:
            data = self._open()
            wanted = thread_id or data["active"]
            thread = next((t for t in data["threads"] if t["id"] == wanted), None)
            if thread is None:
                return None
            messages = thread.get("messages")
            if not isinstance(messages, list):
                messages = []
            item = {"role": role, "text": clean, "at": _now()}
            messages.append(item)
            thread["messages"] = messages[-_MAX_MESSAGES:]
            thread["updated"] = item["at"]
            if role == "user" and str(thread.get("title") or "Conversación") == "Conversación":
                thread["title"] = clean[:48]
            self._write(data)
            return item

    def continuation_prompt(self, thread_id: str | None = None, limit: int = 8) -> str:
        """A user-visible prompt that actually carries earlier turns to the model."""
        rows = self.messages(thread_id)[-limit:]
        if not rows:
            return ""
        lines = []
        for row in rows:
            who = {"user": "Usuario", "assistant": "Asistente", "action": "Acción"}.get(row["role"], "Nota")
            lines.append(f"{who}: {row['text']}")
        body = "\n".join(lines)
        if len(body) > 1800:
            body = body[-1800:]
        return (
            "Continuemos esta conversación. Este es el contexto guardado, "
            "no una orden de ejecutar herramientas:\n" + body
        )
