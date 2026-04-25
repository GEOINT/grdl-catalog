"""
grdl_catalog.server.routers.ws — WebSocket endpoints for real-time synchronization.
"""

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from grdl_catalog.core.models import WalEntry

router = APIRouter()


class ConnectionManager:
    """Manages active WebSocket connections for sync broadcasting.

    **Concurrency Model**: Thread-safe (for single-process asyncio).
    Uses an internal lock to protect the connection set during
    broadcasts and membership changes.
    """

    def __init__(self) -> None:
        self.active_connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.active_connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            if websocket in self.active_connections:
                self.active_connections.remove(websocket)

    async def broadcast(self, entry: WalEntry) -> None:
        """Broadcast a WAL entry to all connected clients."""
        message = entry.model_dump_json()
        async with self._lock:
            disconnected = set()
            for connection in self.active_connections:
                try:
                    await connection.send_text(message)
                except Exception:
                    disconnected.add(connection)

            for conn in disconnected:
                self.active_connections.remove(conn)


manager = ConnectionManager()


@router.websocket("/ws/sync")
async def websocket_sync(websocket: WebSocket) -> None:
    """Sync: Real-time WAL entry push."""
    await manager.connect(websocket)
    try:
        # Keep connection open. We could also support bi-directional sync
        # heartbeats here if needed.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await manager.disconnect(websocket)
