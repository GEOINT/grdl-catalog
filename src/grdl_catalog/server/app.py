"""
grdl_catalog.server.app — FastAPI application initialization.
"""

import asyncio
from pathlib import Path

from fastapi import FastAPI

from grdl_catalog.core.manager import CatalogManager
from grdl_catalog.core.models import WalEntry
from grdl_catalog.server.routers.ws import manager as ws_manager


def create_app(root_dir: Path) -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="grdl-catalog",
        description="Decentralized GRDL Artifact Catalog",
        version="0.1.0",
    )

    # Initialize the CatalogManager with a WebSocket broadcast callback
    # We use a wrapper to handle the async broadcast from the sync callback
    def broadcast_sync(entry: WalEntry) -> None:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(ws_manager.broadcast(entry))
        except RuntimeError:
            pass

    app.state.manager = CatalogManager(root_dir, on_change=broadcast_sync)

    # Include routers
    from grdl_catalog.server.routers.api import router as api_router
    from grdl_catalog.server.routers.ws import router as ws_router

    app.include_router(api_router, prefix="/api/v1")
    app.include_router(ws_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
