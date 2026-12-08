"""
grdl_catalog.core.index — Dual-format YAML-backed artifact and component index.

Implements both the legacy ``IndexStore`` (``Component``) interface and
``grdl.catalog.base.ArtifactCatalogBase`` (``Artifact``), persisting both
``components`` and ``artifacts`` in ``<root>/catalog.yaml`` so
``grdl-runtime``'s ``FilesystemArtifactCatalog`` can read the index directly.
"""

import abc
import threading
from pathlib import Path
from typing import Any

import yaml

from grdl.catalog.base import ArtifactCatalogBase
from grdl.catalog.models import Artifact
from grdl_catalog.core.models import Component, ComponentVersion


class IndexStore(abc.ABC):
    """Abstract base class for component metadata indexing.

    **Concurrency Model**: Implementation dependent. See concrete classes.
    """

    @abc.abstractmethod
    def add_component(self, component: Component) -> None:
        """Add or update a component in the index."""

    @abc.abstractmethod
    def get_component(self, component_id: str) -> Component | None:
        """Retrieve a component by its ID."""

    @abc.abstractmethod
    def list_components(self) -> list[Component]:
        """List all components in the index."""

    @abc.abstractmethod
    def delete_component(self, component_id: str) -> bool:
        """Remove a component from the index."""


class YamlIndexStore(IndexStore, ArtifactCatalogBase):
    """YAML-file-backed index for component and canonical ``Artifact`` metadata.

    **Concurrency Model**: Thread-safe. Uses an internal re-entrant lock
    to protect the in-memory cache and serialize writes to disk.
    Isolation: Read-Committed.
    """

    def __init__(self, root_dir: Path) -> None:
        self._path = Path(root_dir) / "catalog.yaml"
        self._root = Path(root_dir)
        self._root.mkdir(parents=True, exist_ok=True)
        self._components: dict[str, Component] = {}
        self._artifacts: dict[tuple[str, str], dict[str, Any]] = {}
        self._remote_versions: list[dict[str, Any]] = []
        self._next_id = 1
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        """Load the index from disk."""
        if not self._path.exists():
            return

        with open(self._path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
            if not data:
                return

            meta = data.get("catalog_meta") or {}
            self._next_id = int(meta.get("next_id", 1))
            self._remote_versions = list(data.get("remote_versions") or [])

            for cid, cdata in (data.get("components") or {}).items():
                self._components[cid] = Component(**cdata)

            for entry in data.get("artifacts") or []:
                key = (entry["name"], entry["version"])
                self._artifacts[key] = dict(entry)
                if entry.get("id") is not None:
                    self._next_id = max(self._next_id, int(entry["id"]) + 1)

            if not self._artifacts and self._components:
                for comp in self._components.values():
                    self._sync_component_to_artifacts(comp)

    def _save(self) -> None:
        """Save both ``components`` and canonical ``artifacts`` to disk."""
        data = {
            "catalog_meta": {
                "format_version": 1,
                "type": "grdl-catalog-index",
                "next_id": self._next_id,
            },
            "components": {
                cid: c.model_dump() for cid, c in self._components.items()
            },
            "artifacts": list(self._artifacts.values()),
            "remote_versions": list(self._remote_versions),
        }
        with open(self._path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True)

    def _alloc_id(self, name: str, version: str) -> int:
        existing = self._artifacts.get((name, version))
        if existing and existing.get("id") is not None:
            return int(existing["id"])
        art_id = self._next_id
        self._next_id += 1
        return art_id

    def _sync_component_to_artifacts(self, component: Component) -> None:
        """Mirror a ``Component`` and its versions into ``_artifacts``."""
        # Remove stale versions for this component_id
        stale_keys = [
            k
            for k, entry in self._artifacts.items()
            if (
                entry.get("processor_class") == component.component_id
                or entry.get("name") == component.component_id
            )
            and k[1] not in component.versions
        ]
        for k in stale_keys:
            self._artifacts.pop(k, None)

        tags: dict[str, list[str]] = {}
        if component.category:
            tags["category"] = [component.category]
        if component.modalities:
            tags["modality"] = list(component.modalities)
        if component.tags:
            tags["tags"] = list(component.tags)

        for ver, cv in component.versions.items():
            key = (component.component_id, ver)
            existing = self._artifacts.get(key)
            if existing is not None:
                continue
            art_id = self._alloc_id(component.component_id, ver)
            artifact = Artifact(
                id=art_id,
                name=component.component_id,
                version=ver,
                artifact_type="grdl_processor",
                description=component.description,
                author=cv.author or "",
                processor_class=component.component_id,
                processor_version=ver,
                processor_type=component.category or None,
                tags=tags,
                sha256_hash=cv.sha256_hash or None,
                dependencies=list(cv.dependencies),
                published_at=cv.published_at.isoformat(),
                payload={"display_name": component.name},
            )
            self._artifacts[key] = artifact.to_dict()

    def _sync_artifact_to_component(self, artifact: Artifact) -> None:
        """Mirror a canonical ``Artifact`` into ``_components``."""
        from datetime import UTC, datetime

        cid = artifact.processor_class or artifact.name
        comp = self._components.get(cid)
        modalities = (
            artifact.tags.get("modality") or artifact.tags.get("modalities") or []
        )
        category = artifact.processor_type or artifact.artifact_type
        flat_tags = [v for vals in artifact.tags.values() for v in vals]

        if comp is None:
            comp = Component(
                component_id=cid,
                name=artifact.name,
                description=artifact.description,
                category=category,
                modalities=list(modalities),
                latest_version=artifact.version,
                tags=flat_tags,
            )
        else:
            comp.description = artifact.description or comp.description
            if modalities:
                comp.modalities = list(modalities)

        pub_dt = (
            datetime.fromisoformat(artifact.published_at)
            if artifact.published_at
            else datetime.now(UTC)
        )
        comp.versions[artifact.version] = ComponentVersion(
            version=artifact.version,
            sha256_hash=artifact.sha256_hash or "",
            published_at=pub_dt,
            author=artifact.author or None,
            dependencies=list(artifact.dependencies),
        )
        comp.latest_version = artifact.version
        self._components[cid] = comp

    # --- IndexStore (legacy Component) methods ---

    def add_component(self, component: Component) -> None:
        with self._lock:
            self._components[component.component_id] = component
            self._sync_component_to_artifacts(component)
            self._save()

    def get_component(self, component_id: str) -> Component | None:
        with self._lock:
            return self._components.get(component_id)

    def list_components(self) -> list[Component]:
        with self._lock:
            return list(self._components.values())

    def delete_component(self, component_id: str) -> bool:
        with self._lock:
            if component_id in self._components:
                del self._components[component_id]
                to_drop = [
                    k
                    for k, entry in self._artifacts.items()
                    if entry.get("name") == component_id
                    or entry.get("processor_class") == component_id
                ]
                for k in to_drop:
                    self._artifacts.pop(k, None)
                self._save()
                return True
            return False

    # --- ArtifactCatalogBase methods ---

    def add_artifact(self, artifact: Artifact) -> int:
        with self._lock:
            art_id = self._alloc_id(artifact.name, artifact.version)
            artifact.id = art_id
            self._artifacts[(artifact.name, artifact.version)] = artifact.to_dict()
            self._sync_artifact_to_component(artifact)
            self._save()
            return art_id

    def remove_artifact(self, name: str, version: str) -> bool:
        with self._lock:
            entry = self._artifacts.pop((name, version), None)
            if entry is None:
                return False
            cid = entry.get("processor_class") or name
            comp = self._components.get(cid)
            if comp and version in comp.versions:
                comp.versions.pop(version, None)
                if not comp.versions:
                    self._components.pop(cid, None)
            self._save()
            return True

    def get_artifact(self, name: str, version: str) -> Artifact | None:
        with self._lock:
            entry = self._artifacts.get((name, version))
            return Artifact.from_dict(entry) if entry is not None else None

    def list_artifacts(
        self,
        artifact_type: str | None = None,
    ) -> list[Artifact]:
        with self._lock:
            items = [Artifact.from_dict(e) for e in self._artifacts.values()]
            if artifact_type is not None:
                items = [a for a in items if a.artifact_type == artifact_type]
            return items

    def search(self, query: str) -> list[Artifact]:
        with self._lock:
            q = query.lower()
            return [
                Artifact.from_dict(e)
                for e in self._artifacts.values()
                if q in str(e.get("name", "")).lower()
                or q in str(e.get("description", "")).lower()
                or q in str(e.get("processor_class") or "").lower()
            ]

    def search_by_tags(self, tags: dict[str, str]) -> list[Artifact]:
        with self._lock:
            results: list[Artifact] = []
            for entry in self._artifacts.values():
                art_tags = entry.get("tags") or {}
                if all(v in (art_tags.get(k) or []) for k, v in tags.items()):
                    results.append(Artifact.from_dict(entry))
            return results

    def update_remote_version(
        self,
        artifact_id: int,
        source: str,
        latest_version: str,
    ) -> None:
        with self._lock:
            for rv in self._remote_versions:
                if rv["artifact_id"] == artifact_id and rv["source"] == source:
                    rv["latest_version"] = latest_version
                    self._save()
                    return
            self._remote_versions.append(
                {
                    "artifact_id": artifact_id,
                    "source": source,
                    "latest_version": latest_version,
                }
            )
            self._save()

    def close(self) -> None:
        with self._lock:
            self._save()
