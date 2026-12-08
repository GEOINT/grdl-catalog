"""
grdl_catalog.server.routers.api — REST API endpoints for catalog operations.
"""

import io
from datetime import datetime
from typing import Any

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse

from grdl.catalog.base import ArtifactCatalogBase
from grdl.catalog.models import Artifact
from grdl_catalog.core.manager import CatalogManager
from grdl_catalog.core.models import Component, WalEntry
from grdl_catalog.server.auth import authorize_mutation

router = APIRouter()


def get_manager(request: Request) -> CatalogManager:
    """FastAPI dependency to get the CatalogManager from app state."""
    return request.app.state.manager  # type: ignore


@router.get("/components", response_model=list[Component])
async def list_components(
    request: Request,
    q: str | None = None,
    tag: str | None = None,
    modality: str | None = None,
) -> list[Component]:
    """Discovery: List components in the catalog with optional filters."""
    manager = get_manager(request)
    components = manager.list()
    if q:
        ql = q.lower()
        components = [
            c
            for c in components
            if ql in c.component_id.lower()
            or ql in c.name.lower()
            or ql in c.description.lower()
        ]
    if tag:
        tl = tag.lower()
        components = [
            c for c in components if any(tl == t.lower() for t in c.tags)
        ]
    if modality:
        ml = modality.lower()
        components = [
            c for c in components if any(ml == m.lower() for m in c.modalities)
        ]
    return components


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


@router.get("/artifacts", response_model=list[dict[str, Any]])
async def list_artifacts(
    request: Request,
    q: str | None = None,
    artifact_type: str | None = None,
    tag: list[str] | None = Query(default=None),
) -> list[dict[str, Any]]:
    """Discovery: List canonical ``Artifact`` entries with optional filters."""
    manager = get_manager(request)
    artifacts = manager.list_artifacts(artifact_type=artifact_type)
    if q:
        ql = q.lower()
        artifacts = [
            a
            for a in artifacts
            if ql in a.name.lower()
            or ql in a.description.lower()
            or ql in (a.processor_class or "").lower()
        ]
    if tag:
        tag_filters: dict[str, str] = {}
        bare_tags: list[str] = []
        for raw in tag:
            if ":" in raw:
                k, v = raw.split(":", 1)
                tag_filters[k] = v
            else:
                bare_tags.append(raw)
        if tag_filters:
            artifacts = [
                a
                for a in artifacts
                if all(v in a.tags.get(k, []) for k, v in tag_filters.items())
            ]
        if bare_tags:
            artifacts = [
                a
                for a in artifacts
                if all(
                    any(bt in vals for vals in a.tags.values()) for bt in bare_tags
                )
            ]
    return [a.to_dict() for a in artifacts]


@router.get("/artifacts/{name}/{version}", response_model=dict[str, Any])
async def get_artifact(
    name: str, version: str, request: Request
) -> dict[str, Any]:
    """Metadata: Retrieve a canonical ``Artifact`` by name and version."""
    manager = get_manager(request)
    if not isinstance(manager.index, ArtifactCatalogBase):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Index backend does not support Artifact lookups.",
        )
    artifact = manager.index.get_artifact(name, version)
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Artifact '{name}@{version}' not found.",
        )
    return artifact.to_dict()


@router.post("/artifacts", response_model=dict[str, Any])
async def publish_artifact(
    request: Request,
    payload: dict[str, Any] = Body(...),
    subject: str = Depends(authorize_mutation),
) -> dict[str, Any]:
    """Publish: Authenticated canonical ``Artifact`` registration."""
    manager = get_manager(request)
    try:
        artifact = Artifact.from_dict(payload)
        if not artifact.author:
            artifact.author = subject
        saved = manager.publish_artifact(artifact)
        return saved.to_dict()
    except (KeyError, ValueError) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        ) from e


@router.get("/download/{sha256_hash}")
async def download_artifact(sha256_hash: str, request: Request) -> FileResponse:
    """Download: Retrieve an artifact blob by its SHA256 hash."""
    manager = get_manager(request)
    try:
        path = manager.get_artifact_path(sha256_hash)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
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
    modalities: str | None = Form(None),
    author: str | None = Form(None),
    dependencies: str | None = Form(None),
    subject: str = Depends(authorize_mutation),
) -> Component:
    """Publish: Authenticated artifact upload."""
    manager = get_manager(request)
    mod_list = modalities.split(",") if modalities else None
    dep_list = dependencies.split(",") if dependencies else None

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
) -> dict[str, Any]:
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
