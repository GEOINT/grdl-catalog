"""
grdl_catalog.core.manager — Central orchestrator for catalog operations.
"""

import builtins
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from grdl_catalog.core.index import IndexStore, YamlIndexStore
from grdl_catalog.core.models import (
    Component,
    ComponentVersion,
    WalAction,
    WalEntry,
)
from grdl_catalog.core.store import ComponentFileStore, ComponentStore
from grdl_catalog.core.wal import ChangeLog


class CatalogManager:
    """Manages the lifecycle of components in a local catalog.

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
    ):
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
        stream: BinaryIO,
        name: str | None = None,
        description: str | None = None,
        category: str | None = None,
        modalities: list[str] | None = None,
        author: str | None = None,
        dependencies: list[str] | None = None,
    ) -> Component:
        """Publish a new version of a component."""
        with self._mutation_lock:
            # 1. Store the blob and get its hash
            sha256_hash = self.store.put(stream)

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
                hash=sha256_hash,
                ts=now,
                aut=author,
                deps=dependencies or [],
            )

            component.versions[version] = cv
            # Update latest version if this is higher (simplistic lexicographical for now)
            if version >= component.latest_version:
                component.latest_version = version

            self.index.add_component(component)

            # 3. Append to WAL
            entry = WalEntry(
                ts=now,
                act=WalAction.PUBLISH,
                cid=component_id,
                ver=version,
                hash=sha256_hash,
                meta=cv.model_dump(),
            )
            self.wal.append(entry)

            # 4. Trigger callback
            if self.on_change:
                self.on_change(entry)

            return component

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
                            component.latest_version = max(component.versions.keys())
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
                # Yank entire component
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

    def get_changes(self, since: datetime) -> builtins.list[WalEntry]:
        """Query the change log."""
        return self.wal.query(since)

    def get_artifact_path(self, sha256_hash: str) -> Path | None:
        """Get the path to an artifact blob."""
        return self.store.get(sha256_hash)
