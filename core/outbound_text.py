"""Text typed before the conversation session exists.

A message stays pending until a session accepts it. A failed send puts it
back. Claiming it moves it to "sending", so a second flush cannot deliver
the same message twice.
"""
from __future__ import annotations

import threading


class OutboundText:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[dict] = []
        self._seq = 0

    def enqueue(self, text: str) -> dict:
        clean = " ".join(str(text or "").split())
        if not clean:
            raise ValueError("mensaje vacío")
        with self._lock:
            self._seq += 1
            item = {"id": self._seq, "text": clean, "state": "pending"}
            self._items.append(item)
            return dict(item)

    def pending(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._items if item["state"] == "pending"]

    def claim(self) -> list[dict]:
        with self._lock:
            claimed = []
            for item in self._items:
                if item["state"] == "pending":
                    item["state"] = "sending"
                    claimed.append(dict(item))
            return claimed

    def ack(self, item_id: int) -> None:
        with self._lock:
            self._items = [item for item in self._items if item["id"] != item_id]

    def release(self, item_id: int) -> None:
        with self._lock:
            for item in self._items:
                if item["id"] == item_id and item["state"] == "sending":
                    item["state"] = "pending"


async def deliver_pending(queue: OutboundText, send) -> list[int]:
    """Send each claimed message once. On failure, return it and the rest to pending."""
    claimed = queue.claim()
    sent: list[int] = []
    for index, item in enumerate(claimed):
        try:
            await send(item["text"])
        except Exception:
            queue.release(item["id"])
            for later in claimed[index + 1:]:
                queue.release(later["id"])
            raise
        queue.ack(item["id"])
        sent.append(item["id"])
    return sent
