"""
grdl_catalog.core.sneakernet — Disconnected export/import logic.
"""

import io
import json
import tarfile
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, cast

from grdl_catalog.core.manager import CatalogManager


def export_bundle(
    manager: CatalogManager, dest_path: Path, since: datetime | None = None
) -> int:
    """Package WAL entries and corresponding artifacts into a tarball."""
    entries = manager.get_changes(since or datetime.min)
    if not entries:
        return 0

    hashes_to_include = {e.sha256_hash for e in entries if e.sha256_hash}

    with tarfile.open(dest_path, "w:gz") as tar:
        # 1. Add manifest (the WAL entries) - use aliases for stable wire format
        manifest_data = [e.model_dump(by_alias=True) for e in entries]
        manifest_bytes = json.dumps(manifest_data, indent=2, default=str).encode(
            "utf-8"
        )

        tarinfo = tarfile.TarInfo(name="manifest.json")
        tarinfo.size = len(manifest_bytes)
        tar.addfile(tarinfo, io.BytesIO(manifest_bytes))

        # 2. Add artifacts
        added_count = 0
        for sha256 in hashes_to_include:
            path = manager.get_artifact_path(sha256)
            if path and path.exists():
                tar.add(path, arcname=f"blobs/{sha256}")
                added_count += 1

    return added_count


def import_bundle(manager: CatalogManager, bundle_path: Path) -> int:
    """Extract a sneakernet bundle and merge into the local catalog."""
    with tarfile.open(bundle_path, "r:gz") as tar:
        # 1. Read manifest
        manifest_file = tar.extractfile("manifest.json")
        if not manifest_file:
            raise ValueError("Bundle missing manifest.json")

        manifest_data = json.load(manifest_file)

        imported_count = 0
        for entry_data in manifest_data:
            # We must use aliased names when parsing the manifest json
            sha256 = entry_data.get("hash")
            cid = entry_data.get("cid")
            ver = entry_data.get("ver")
            act = entry_data.get("act")
            meta = entry_data.get("meta", {})

            # 2. Extract blob if present and not already in store
            if sha256 and not manager.store.exists(sha256):
                try:
                    blob_file = tar.extractfile(f"blobs/{sha256}")
                    if blob_file:
                        manager.store.put(cast(BinaryIO, blob_file))
                except KeyError:
                    pass

            # 3. Update index and WAL
            from grdl_catalog.core.models import WalAction

            if act == WalAction.PUBLISH and cid and ver:
                existing = manager.index.get_component(cid)
                if not existing:
                    manager.publish(
                        component_id=cid,
                        version=ver,
                        stream=io.BytesIO(
                            b""
                        ),  # Not used since store.exists is true now
                        name=meta.get("nam", cid),
                        description=meta.get("dsc", "Imported from bundle"),
                        category=meta.get("cat", "imported"),
                        author=meta.get("aut"),
                    )
                else:
                    # Just add the version
                    manager.publish(
                        component_id=cid,
                        version=ver,
                        stream=io.BytesIO(b""),
                        name=existing.name,
                        description=existing.description,
                        category=existing.category,
                    )

            imported_count += 1

    return imported_count
