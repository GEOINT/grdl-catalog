"""
grdl_catalog.core.sneakernet — Disconnected export/import logic.
"""

import io
import json
import tarfile
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, cast

from grdl.catalog.models import Artifact
from grdl_catalog.core.manager import CatalogManager
from grdl_catalog.core.models import WalAction


def export_bundle(
    manager: CatalogManager, dest_path: Path, since: datetime | None = None
) -> int:
    """Package WAL entries and corresponding artifacts into a tarball."""
    entries = manager.get_changes(since or datetime.min)
    if not entries:
        return 0

    hashes_to_include = {e.sha256_hash for e in entries if e.sha256_hash}

    with tarfile.open(dest_path, "w:gz") as tar:
        manifest_data = [e.model_dump(by_alias=True) for e in entries]
        manifest_bytes = json.dumps(manifest_data, indent=2, default=str).encode(
            "utf-8"
        )

        tarinfo = tarfile.TarInfo(name="manifest.json")
        tarinfo.size = len(manifest_bytes)
        tar.addfile(tarinfo, io.BytesIO(manifest_bytes))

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
        manifest_file = tar.extractfile("manifest.json")
        if not manifest_file:
            raise ValueError("Bundle missing manifest.json")

        manifest_data = json.load(manifest_file)

        imported_count = 0
        for entry_data in manifest_data:
            sha256 = entry_data.get("hash")
            cid = entry_data.get("cid")
            ver = entry_data.get("ver")
            act = entry_data.get("act")
            meta = entry_data.get("meta") or {}

            if sha256 and not manager.store.exists(sha256):
                try:
                    blob_file = tar.extractfile(f"blobs/{sha256}")
                    if blob_file:
                        manager.store.put(cast(BinaryIO, blob_file))
                except KeyError:
                    pass

            if act == WalAction.PUBLISH and cid and ver:
                if "artifact_type" in meta:
                    artifact = Artifact.from_dict(meta)
                    if sha256 and not artifact.sha256_hash:
                        artifact.sha256_hash = sha256
                    manager.publish_artifact(artifact)
                else:
                    existing = manager.index.get_component(cid)
                    if not existing:
                        manager.publish(
                            component_id=cid,
                            version=ver,
                            sha256_hash=sha256,
                            name=meta.get("nam", cid),
                            description=meta.get("dsc", "Imported from bundle"),
                            category=meta.get("cat", "imported"),
                            author=meta.get("aut"),
                            dependencies=meta.get("deps"),
                        )
                    else:
                        manager.publish(
                            component_id=cid,
                            version=ver,
                            sha256_hash=sha256,
                            name=existing.name,
                            description=existing.description,
                            category=existing.category,
                            author=meta.get("aut"),
                            dependencies=meta.get("deps"),
                        )
                imported_count += 1
            elif act == WalAction.YANK and cid:
                target_ver = None if ver in (None, "*") else ver
                if manager.yank(cid, version=target_ver):
                    imported_count += 1

    return imported_count
