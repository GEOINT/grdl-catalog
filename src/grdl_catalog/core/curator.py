"""
grdl_catalog.core.curator — Upstream catalog curation and merging engine.

Aggregates multiple upstream catalogs (mounted filesystems, standalone YAML
catalogs, remote ``grdl-catalog`` HTTP servers, and installed
``grdl.catalogs`` Python entry points) into a single curated ``CatalogManager``
endpoint with priority-based conflict resolution and allow/deny filters.
"""

from __future__ import annotations

import importlib.metadata
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from pydantic import BaseModel, Field

from grdl.catalog.models import Artifact
from grdl.catalog.store import DEFAULT_INDEX_FILENAME, FileSystemBlobStore
from grdl_catalog.core.manager import CatalogManager


class UpstreamSource(BaseModel):
    """Configuration for a single upstream catalog source."""

    name: str
    source_type: Literal["filesystem", "yaml", "remote_http", "entry_points"]
    uri: str = ""
    priority: int = 100
    allow_types: list[str] | None = None
    deny_names: list[str] | None = None
    allow_tags: dict[str, str] | None = None


class CurationReport(BaseModel):
    """Summary metrics from a curation merge run."""

    sources_processed: int = 0
    artifacts_merged: int = 0
    artifacts_skipped: int = 0
    blobs_copied: int = 0
    errors: list[str] = Field(default_factory=list)


class CatalogCurator:
    """Curates and merges multiple upstream catalogs into one ``CatalogManager``."""

    def __init__(
        self,
        manager: CatalogManager,
        sources: list[UpstreamSource],
    ) -> None:
        self.manager = manager
        self.sources = sorted(sources, key=lambda s: s.priority)

    @classmethod
    def from_yaml_config(
        cls, manager: CatalogManager, config_path: Path
    ) -> CatalogCurator:
        """Load upstream sources from a YAML file (key ``sources``)."""
        with open(config_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        raw_sources = data.get("sources") or []
        sources = [UpstreamSource(**item) for item in raw_sources]
        return cls(manager, sources)

    def curate(self) -> CurationReport:
        """Fetch, filter, merge, and copy blobs from all upstream sources."""
        report = CurationReport()
        seen_keys: set[tuple[str, str]] = set()

        for source in self.sources:
            report.sources_processed += 1
            try:
                artifacts, blob_fetcher = self._load_source(source)
            except Exception as exc:
                report.errors.append(f"{source.name}: {exc}")
                continue

            for artifact in artifacts:
                if not self._matches_filters(artifact, source):
                    report.artifacts_skipped += 1
                    continue

                key = (artifact.name, artifact.version)
                if key in seen_keys:
                    report.artifacts_skipped += 1
                    continue

                seen_keys.add(key)
                artifact.source_catalog = source.name

                if (
                    artifact.sha256_hash
                    and not self.manager.store.exists(artifact.sha256_hash)
                    and blob_fetcher is not None
                ):
                    copied = blob_fetcher(artifact.sha256_hash)
                    if copied:
                        report.blobs_copied += 1

                self.manager.publish_artifact(artifact)
                report.artifacts_merged += 1

        return report

    def _matches_filters(
        self, artifact: Artifact, source: UpstreamSource
    ) -> bool:
        if source.allow_types is not None and (
            artifact.artifact_type not in source.allow_types
        ):
            return False
        if source.deny_names is not None and artifact.name in source.deny_names:
            return False
        if source.allow_tags is not None:
            for tag_key, tag_val in source.allow_tags.items():
                if tag_val not in artifact.tags.get(tag_key, []):
                    return False
        return True

    def _load_source(
        self, source: UpstreamSource
    ) -> tuple[list[Artifact], Any]:
        if source.source_type == "filesystem":
            root = Path(source.uri)
            index_path = root / DEFAULT_INDEX_FILENAME
            artifacts = self._read_yaml_artifacts(index_path)
            upstream_store = FileSystemBlobStore(root)

            def _copy_fs_blob(digest: str) -> bool:
                if not upstream_store.exists(digest):
                    return False
                with upstream_store.open(digest) as stream:
                    self.manager.store.put(stream)
                return True

            return artifacts, _copy_fs_blob

        if source.source_type == "yaml":
            return self._read_yaml_artifacts(Path(source.uri)), None

        if source.source_type == "remote_http":
            base = source.uri.rstrip("/")
            with httpx.Client(timeout=30.0) as client:
                resp = client.get(f"{base}/api/v1/artifacts")
                resp.raise_for_status()
                artifacts = [Artifact.from_dict(item) for item in resp.json()]

            def _copy_http_blob(digest: str) -> bool:
                import io

                with httpx.Client(timeout=60.0) as client:
                    r = client.get(f"{base}/api/v1/download/{digest}")
                    if r.status_code != 200:
                        return False
                    self.manager.store.put(io.BytesIO(r.content))
                    return True

            return artifacts, _copy_http_blob

        if source.source_type == "entry_points":
            artifacts = []
            eps = importlib.metadata.entry_points(group="grdl.catalogs")
            for ep in eps:
                loader = ep.load()
                cat_path = Path(loader())
                if cat_path.is_file():
                    artifacts.extend(self._read_yaml_artifacts(cat_path))
            return artifacts, None

        raise ValueError(f"Unsupported upstream source_type: {source.source_type!r}")

    @staticmethod
    def _read_yaml_artifacts(yaml_path: Path) -> list[Artifact]:
        if not yaml_path.exists():
            return []
        with open(yaml_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return [Artifact.from_dict(item) for item in (data.get("artifacts") or [])]

