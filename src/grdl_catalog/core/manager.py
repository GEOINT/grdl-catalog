"""
grdl_catalog.core.manager — Central orchestrator for catalog operations.
"""

import builtins
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from packaging.version import InvalidVersion, Version

from grdl.catalog.base import ArtifactCatalogBase
from grdl.catalog.models import Artifact
from grdl_catalog.core.index import IndexStore, YamlIndexStore
from grdl_catalog.core.models import (
    Component,
    ComponentVersion,
    WalAction,
    WalEntry,
)
from grdl_catalog.core.store import ComponentFileStore, ComponentStore
from grdl_catalog.core.wal import ChangeLog


def _version_key(version_str: str) -> tuple[int, Version | str]:
    """Return a sortable SemVer key with string fallback for non-PEP440 tags."""
    try:
        return (1, Version(version_str))
    except InvalidVersion:
        return (0, version_str)


class CatalogManager:
    """Manages the lifecycle of components and artifacts in a local catalog.

    **Concurrency Model**: Thread-safe. Uses an internal lock to
    ensure atomicity of multi-step mutation operations (e.g.,
    publish = store + index + wal).
    """

    def __init__(
        self,
        root_dir: Path,
        store: ComponentStore | None = None,
        index: IndexStore | None = None,
        wal: ChangeLog | None = None,
        on_change: Callable[[WalEntry], None] | None = None,
    ) -> None:
        self.root = Path(root_dir)
        self.root.mkdir(parents=True, exist_ok=True)

        self.store = store or ComponentFileStore(self.root)
        self.index = index or YamlIndexStore(self.root)
        self.wal = wal or ChangeLog(self.root)
        self.on_change = on_change
        self._mutation_lock = threading.Lock()

    def publish(
        self,
        component_id: str,
        version: str,
        stream: BinaryIO | None = None,
        name: str | None = None,
        description: str | None = None,
        category: str | None = None,
        modalities: list[str] | None = None,
        author: str | None = None,
        dependencies: list[str] | None = None,
        sha256_hash: str | None = None,
    ) -> Component:
        """Publish a new version of a component."""
        with self._mutation_lock:
            # 1. Store the blob (if stream given) or use pre-computed digest
            if stream is not None:
                resolved_hash = self.store.put(stream)
            elif sha256_hash:
                resolved_hash = sha256_hash.lower()
            else:
                raise ValueError("Either stream or sha256_hash must be provided.")

            now = datetime.now(UTC)

            # 2. Update the index
            component = self.index.get_component(component_id)
            if component is None:
                if not all([name, description, category]):
                    raise ValueError(
                        f"New component '{component_id}' requires name, "
                        "description, and category."
                    )
                component = Component(
                    cid=component_id,
                    nam=name or "",
                    dsc=description or "",
                    cat=category or "",
                    mod=modalities or [],
                    lver=version,
                )

            cv = ComponentVersion(
                ver=version,
                hash=resolved_hash,
                ts=now,
                aut=author,
                deps=dependencies or [],
            )

            component.versions[version] = cv
            if not component.latest_version or _version_key(version) >= _version_key(
                component.latest_version
            ):
                component.latest_version = version

            self.index.add_component(component)

            # 3. Append to WAL
            entry = WalEntry(
                ts=now,
                act=WalAction.PUBLISH,
                cid=component_id,
                ver=version,
                hash=resolved_hash,
                meta={
                    "nam": component.name,
                    "dsc": component.description,
                    "cat": component.category,
                    **cv.model_dump(),
                },
            )
            self.wal.append(entry)

            # 4. Trigger callback
            if self.on_change:
                self.on_change(entry)

            return component

    def publish_artifact(
        self,
        artifact: Artifact,
        stream: BinaryIO | None = None,
    ) -> Artifact:
        """Publish a canonical ``grdl.catalog.Artifact`` (processor or workflow)."""
        with self._mutation_lock:
            if stream is not None:
                artifact.sha256_hash = self.store.put(stream)

            now = datetime.now(UTC)
            if artifact.published_at is None:
                artifact.published_at = now.isoformat()

            if isinstance(self.index, ArtifactCatalogBase):
                self.index.add_artifact(artifact)
            else:
                raise TypeError(
                    f"Index backend {type(self.index).__name__} does not implement ArtifactCatalogBase"
                )

            entry = WalEntry(
                ts=now,
                act=WalAction.PUBLISH,
                cid=artifact.processor_class or artifact.name,
                ver=artifact.version,
                hash=artifact.sha256_hash or "",
                meta=artifact.to_dict(),
            )
            self.wal.append(entry)

            if self.on_change:
                self.on_change(entry)

            return artifact

    def yank(self, component_id: str, version: str | None = None) -> bool:
        """Remove a version or an entire component from the catalog."""
        with self._mutation_lock:
            component = self.index.get_component(component_id)
            if component is None:
                return False

            now = datetime.now(UTC)

            if version:
                if version in component.versions:
                    cv = component.versions.pop(version)
                    if component.latest_version == version:
                        if component.versions:
                            component.latest_version = max(
                                component.versions.keys(), key=_version_key
                            )
                        else:
                            component.latest_version = ""

                    self.index.add_component(component)

                    entry = WalEntry(
                        ts=now,
                        act=WalAction.YANK,
                        cid=component_id,
                        ver=version,
                        hash=cv.sha256_hash,
                    )
                    self.wal.append(entry)
                    if self.on_change:
                        self.on_change(entry)
                    return True
            else:
                latest_cv = component.versions.get(component.latest_version)
                self.index.delete_component(component_id)
                entry = WalEntry(
                    ts=now,
                    act=WalAction.YANK,
                    cid=component_id,
                    ver="*",
                    hash=latest_cv.sha256_hash if latest_cv else "",
                )
                self.wal.append(entry)
                if self.on_change:
                    self.on_change(entry)
                return True

            return False

    def list(self) -> list[Component]:
        """List all components."""
        return self.index.list_components()

    def list_artifacts(
        self, artifact_type: str | None = None
    ) -> builtins.list[Artifact]:
        """List all canonical ``Artifact`` entries in the catalog."""
        if isinstance(self.index, ArtifactCatalogBase):
            return self.index.list_artifacts(artifact_type=artifact_type)
        return []

    def get_changes(self, since: datetime) -> builtins.list[WalEntry]:
        """Query the change log."""
        return self.wal.query(since)

    def get_artifact_path(self, sha256_hash: str) -> Path | None:
        """Get the path to an artifact blob."""
        return self.store.get(sha256_hash)
