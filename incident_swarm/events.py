"""Event stream for one request (R7.1).

Hooks and tools may run on worker threads, so emit() is thread-safe. Events are kept in
`history` (for tests and the final result) and, once a loop is bound, pushed to an
asyncio queue that the streaming service drains.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

EVENT_TYPES = frozenset({"handoff", "tool", "evidence", "proposal", "final", "limit_reached", "error"})
_DONE = object()


class EventSink:
    def __init__(self) -> None:
        self.history: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[Any] | None = None

    def bind(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()

    def emit(self, type_: str, **fields: Any) -> dict[str, Any]:
        if type_ not in EVENT_TYPES:
            raise ValueError(f"unknown event type {type_}")
        event = {"type": type_, "ts": datetime.now(UTC).isoformat(timespec="milliseconds"), **fields}
        with self._lock:
            self.history.append(event)
        if self._loop and self._queue is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, event)
        return event

    def close(self) -> None:
        if self._loop and self._queue is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, _DONE)

    async def drain(self) -> AsyncIterator[dict[str, Any]]:
        """Yield events until close() is called."""
        assert self._queue is not None, "bind() first"
        while True:
            item = await self._queue.get()
            if item is _DONE:
                return
            yield item
