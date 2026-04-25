"""
grdl_catalog.core.models — Data models for components and synchronization.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def _get_utc_now() -> datetime:
    return datetime.now(UTC)


class WalAction(StrEnum):
    """Actions recorded in the Write-Ahead Log."""

    PUBLISH = "publish"
    YANK = "yank"


class WalEntry(BaseModel):
    """A single entry in the date-partitioned Write-Ahead Log."""

    model_config = ConfigDict(populate_by_name=True)

    timestamp: datetime = Field(default_factory=_get_utc_now, alias="ts")
    action: WalAction = Field(..., alias="act")
    component_id: str = Field(..., alias="cid")
    version: str = Field(..., alias="ver")
    sha256_hash: str = Field(..., alias="hash")
    metadata: dict[str, Any] = Field(default_factory=dict, alias="meta")


class ComponentVersion(BaseModel):
    """Metadata for a specific version of a component."""

    model_config = ConfigDict(populate_by_name=True)

    version: str = Field(..., alias="ver")
    sha256_hash: str = Field(..., alias="hash")
    published_at: datetime = Field(..., alias="ts")
    author: str | None = Field(None, alias="aut")
    dependencies: list[str] = Field(default_factory=list, alias="deps")
    extras: dict[str, Any] = Field(default_factory=dict, alias="ext")


class Component(BaseModel):
    """High-level component definition."""

    model_config = ConfigDict(populate_by_name=True)

    component_id: str = Field(..., alias="cid")
    name: str = Field(..., alias="nam")
    description: str = Field(..., alias="dsc")
    category: str = Field(..., alias="cat")
    modalities: list[str] = Field(default_factory=list, alias="mod")
    latest_version: str = Field(..., alias="lver")
    versions: dict[str, ComponentVersion] = Field(default_factory=dict, alias="vers")
    tags: list[str] = Field(default_factory=list, alias="tags")
