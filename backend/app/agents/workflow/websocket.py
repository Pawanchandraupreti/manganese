"""In-process WebSocket fanout for workflow progress and reconnect snapshots."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import WebSocket


class WorkflowConnectionManager:
    """Broadcast workflow events to connected clients in this API process."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    @asynccontextmanager
    async def subscribe(self, workflow_id: str) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers[workflow_id].add(queue)
        try:
            yield queue
        finally:
            self._subscribers[workflow_id].discard(queue)
            if not self._subscribers[workflow_id]:
                self._subscribers.pop(workflow_id, None)

    async def publish(self, workflow_id: str, event: dict[str, Any]) -> None:
        for queue in tuple(self._subscribers.get(workflow_id, ())):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(event)

    async def stream(self, websocket: WebSocket, workflow_id: str,
                     snapshot_loader: Callable[[], Awaitable[dict[str, Any]]]) -> None:
        await websocket.accept()
        async with self.subscribe(workflow_id) as queue:
            await websocket.send_json({"type": "snapshot", "state": await snapshot_loader()})
            sender = asyncio.create_task(_send_events(websocket, queue))
            receiver = asyncio.create_task(_receive_disconnect(websocket))
            done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                if task.exception() is not None:
                    raise task.exception()


async def _send_events(websocket: WebSocket, queue: asyncio.Queue[dict[str, Any]]) -> None:
    while True:
        await websocket.send_json(await queue.get())


async def _receive_disconnect(websocket: WebSocket) -> None:
    while True:
        await websocket.receive_text()


workflow_connections = WorkflowConnectionManager()
