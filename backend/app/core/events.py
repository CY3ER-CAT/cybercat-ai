"""In-process publish/subscribe used to feed WebSocket clients. Call only from the event loop thread."""
import asyncio
from contextlib import contextmanager


class EventBus:
    def __init__(self) -> None:
        self._queues: set[asyncio.Queue] = set()

    def publish(self, kind: str, **data) -> None:
        for queue in list(self._queues):
            if queue.full():  # a stalled client loses old events, never blocks the app
                queue.get_nowait()
            queue.put_nowait({"type": kind, **data})

    @contextmanager
    def subscribe(self):
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._queues.add(queue)
        try:
            yield queue
        finally:
            self._queues.discard(queue)


bus = EventBus()
