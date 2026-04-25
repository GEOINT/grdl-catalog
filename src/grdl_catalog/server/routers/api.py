"""
grdl_catalog.server.routers.api — REST API endpoints for catalog operations.
"""

import io
from datetime import datetime

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse

from grdl_catalog.core.manager import CatalogManager
from grdl_catalog.core.models import Component, WalEntry
from grdl_catalog.server.auth import authorize_mutation

router = APIRouter()


def get_manager(request: Request) -> CatalogManager:
    """FastAPI dependency to get the CatalogManager from app state."""
    return request.app.state.manager  # type: ignore


@router.get("/components", response_model=list[Component])
async def list_components(request: Request) -> list[Component]:
    """Discovery: List all components in the catalog."""
    manager = get_manager(request)
    return manager.list()


@router.get("/components/{component_id}", response_model=Component)
async def get_component(component_id: str, request: Request) -> Component:
    """Metadata: Retrieve a component by its ID."""
    manager = get_manager(request)
    component = manager.index.get_component(component_id)
    if not component:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Component '{component_id}' not found.",
        )
    return component


@router.get("/download/{sha256_hash}")
async def download_artifact(sha256_hash: str, request: Request) -> FileResponse:
    """Download: Retrieve an artifact blob by its SHA256 hash."""
    manager = get_manager(request)
    path = manager.get_artifact_path(sha256_hash)
    if not path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Artifact with hash '{sha256_hash}' not found.",
        )
    return FileResponse(path)


@router.post("/publish", response_model=Component)
async def publish_component(
    request: Request,
    component_id: str = Form(...),
    version: str = Form(...),
    artifact: UploadFile = File(...),
    name: str | None = Form(None),
    description: str | None = Form(None),
    category: str | None = Form(None),
    modalities: str | None = Form(None),  # Comma-separated
    author: str | None = Form(None),
    dependencies: str | None = Form(None),  # Comma-separated
    subject: str = Depends(authorize_mutation),
) -> Component:
    """Publish: Authenticated artifact upload."""
    manager = get_manager(request)
    mod_list = modalities.split(",") if modalities else None
    dep_list = dependencies.split(",") if dependencies else None

    # Read the file into a stream
    content = await artifact.read()
    stream = io.BytesIO(content)

    try:
        component = manager.publish(
            component_id=component_id,
            version=version,
            stream=stream,
            name=name,
            description=description,
            category=category,
            modalities=mod_list,
            author=author or subject,
            dependencies=dep_list,
        )
        return component
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        ) from e


@router.delete("/components/{component_id}", response_model=dict)
async def yank_component(
    request: Request,
    component_id: str,
    version: str | None = None,
    subject: str = Depends(authorize_mutation),
) -> dict:
    """Yank: Authenticated removal of a component or version."""
    manager = get_manager(request)
    success = manager.yank(component_id, version=version)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Component '{component_id}' or version '{version}' not found.",
        )
    return {"status": "yanked", "cid": component_id, "ver": version}


@router.get("/sync/changes", response_model=list[WalEntry])
async def query_changes(
    request: Request,
    since: str,
) -> list[WalEntry]:
    """Sync: Retrieve WAL entries since a timestamp."""
    manager = get_manager(request)
    try:
        since_dt = datetime.fromisoformat(since)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid ISO-8601 timestamp format for 'since'.",
        ) from e

    return manager.get_changes(since_dt)
