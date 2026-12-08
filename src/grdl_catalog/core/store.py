"""
grdl_catalog.core.store — Immutable artifact blob storage.

Adopts the canonical ``ArtifactBlobStore`` and ``FileSystemBlobStore``
contracts from ``grdl.catalog.store`` so ``grdl-catalog`` and
``grdl-runtime`` address the exact same on-disk ``blobs/`` layout.
"""

from pathlib import Path

from grdl.catalog.store import ArtifactBlobStore, FileSystemBlobStore

ComponentStore = ArtifactBlobStore


class ComponentFileStore(FileSystemBlobStore):
    """Filesystem-based content-addressable storage for component blobs."""

    def __init__(self, root_dir: str | Path) -> None:
        super().__init__(root_dir)


__all__ = ["ArtifactBlobStore", "ComponentStore", "ComponentFileStore", "FileSystemBlobStore"]
