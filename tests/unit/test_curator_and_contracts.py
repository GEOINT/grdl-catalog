"""Unit and cross-repo E2E tests for grdl-catalog contracts, curation, and bug fixes."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from grdl.catalog import Artifact, ArtifactBlobStore, FileSystemBlobStore
from grdl_catalog.core.curator import CatalogCurator, UpstreamSource
from grdl_catalog.core.manager import CatalogManager
from grdl_catalog.core.sneakernet import export_bundle, import_bundle
from grdl_catalog.core.store import ComponentFileStore
from grdl_catalog.server.app import create_app

grdl_rt = pytest.importorskip("grdl_rt")
from grdl_rt.catalog import FilesystemArtifactCatalog, open_catalog
from grdl_rt.execution.tags import ImageModality, WorkflowTags
from grdl_rt.execution.workflow import ProcessingStep, WorkflowDefinition


def test_store_inherits_grdl_contract(tmp_path: Path) -> None:
    store = ComponentFileStore(tmp_path)
    assert isinstance(store, ArtifactBlobStore)
    assert isinstance(store, FileSystemBlobStore)

    payload = b"atomic-blob-test"
    digest = store.put(io.BytesIO(payload))
    assert digest == hashlib.sha256(payload).hexdigest()
    assert store.verify(digest) is True

    with pytest.raises(ValueError, match="SHA-256"):
        store.get("../invalid")


def test_semver_latest_version_ordering(tmp_path: Path) -> None:
    mgr = CatalogManager(tmp_path)
    mgr.publish(
        component_id="sar.filter",
        version="1.9.0",
        stream=io.BytesIO(b"v1.9.0"),
        name="SAR Filter",
        description="Filter",
        category="filter",
    )
    comp = mgr.publish(
        component_id="sar.filter",
        version="1.10.0",
        stream=io.BytesIO(b"v1.10.0"),
    )
    assert comp.latest_version == "1.10.0"

    # Publishing an older patch should not downgrade latest_version
    comp2 = mgr.publish(
        component_id="sar.filter",
        version="1.8.0",
        stream=io.BytesIO(b"v1.8.0"),
    )
    assert comp2.latest_version == "1.10.0"


def test_sneakernet_preserves_sha256_and_yank(tmp_path: Path) -> None:
    src_mgr = CatalogManager(tmp_path / "src")
    payload = b"real-wheel-bytes"
    expected_sha = hashlib.sha256(payload).hexdigest()

    src_mgr.publish(
        component_id="enclave.det",
        version="1.0.0",
        stream=io.BytesIO(payload),
        name="Enclave Detector",
        description="Detector",
        category="detection",
    )
    src_mgr.publish(
        component_id="enclave.old",
        version="0.1.0",
        stream=io.BytesIO(b"old"),
        name="Old Detector",
        description="Old",
        category="detection",
    )
    src_mgr.yank("enclave.old", version="0.1.0")

    bundle = tmp_path / "sync.tar.gz"
    exported = export_bundle(src_mgr, bundle)
    assert exported >= 1

    dst_mgr = CatalogManager(tmp_path / "dst")
    imported = import_bundle(dst_mgr, bundle)
    assert imported >= 2

    comp = dst_mgr.index.get_component("enclave.det")
    assert comp is not None
    assert comp.versions["1.0.0"].sha256_hash == expected_sha
    assert dst_mgr.store.verify(expected_sha) is True

    old_comp = dst_mgr.index.get_component("enclave.old")
    assert old_comp is not None
    assert "0.1.0" not in old_comp.versions


def test_curator_priority_filtering_and_cross_repo_e2e(tmp_path: Path) -> None:
    # Upstream 1 (high priority filesystem catalog with a grdl_processor + blob)
    up1_root = tmp_path / "upstream_fs"
    up1_mgr = CatalogManager(up1_root)
    wheel_bytes = b"curated-sar-detector-wheel"
    wheel_sha = hashlib.sha256(wheel_bytes).hexdigest()
    proc_art = Artifact(
        name="MaritimeDetector",
        version="2.0.0",
        artifact_type="grdl_processor",
        description="Primary maritime detector",
        processor_class="org_sar.MaritimeDetector",
        processor_type="detector",
        tags={"modality": ["SAR"]},
    )
    up1_mgr.publish_artifact(proc_art, stream=io.BytesIO(wheel_bytes))

    # Blocked artifact to verify deny_names filter
    blocked = Artifact(
        name="DeprecatedOp",
        version="0.1.0",
        artifact_type="grdl_processor",
        description="Should be filtered out",
    )
    up1_mgr.publish_artifact(blocked)

    # Upstream 2 (lower priority YAML catalog with a duplicate + a grdl-runtime Workflow)
    up2_root = tmp_path / "upstream_wf"
    up2_mgr = CatalogManager(up2_root)
    dup_proc = Artifact(
        name="MaritimeDetector",
        version="2.0.0",
        artifact_type="grdl_processor",
        description="Lower priority duplicate should lose",
    )
    up2_mgr.publish_artifact(dup_proc)

    wf = WorkflowDefinition(
        name="MaritimePipeline",
        version="1.0.0",
        description="End-to-end maritime SAR workflow",
        steps=[ProcessingStep("MaritimeDetector", "2.0.0", params={"threshold": 5.0})],
        tags=WorkflowTags(modalities=[ImageModality.SAR]),
    )
    up2_mgr.publish_artifact(wf.to_catalog_artifact(author="steven"))

    # Curate both into a single curated catalog root
    curated_root = tmp_path / "curated"
    curated_mgr = CatalogManager(curated_root)
    sources = [
        UpstreamSource(
            name="enclave-fs",
            source_type="filesystem",
            uri=str(up1_root),
            priority=10,
            deny_names=["DeprecatedOp"],
        ),
        UpstreamSource(
            name="workflow-yaml",
            source_type="yaml",
            uri=str(up2_root / "catalog.yaml"),
            priority=20,
        ),
    ]
    report = CatalogCurator(curated_mgr, sources).curate()
    assert report.sources_processed == 2
    assert report.artifacts_merged == 2
    assert report.artifacts_skipped == 2
    assert report.blobs_copied == 1
    assert report.errors == []

    # Verify grdl-runtime reads curated catalog & blob directly via mounted filesystem
    with open_catalog(curated_root) as fs_cat:
        assert isinstance(fs_cat, FilesystemArtifactCatalog)
        procs = fs_cat.list_artifacts(artifact_type="grdl_processor")
        wfs = fs_cat.list_artifacts(artifact_type="grdk_workflow")
        assert len(procs) == 1
        assert procs[0].description == "Primary maritime detector"
        assert procs[0].source_catalog == "enclave-fs"
        assert procs[0].sha256_hash == wheel_sha
        assert fs_cat.verify_blob(wheel_sha) is True

        assert len(wfs) == 1
        assert wfs[0].name == "MaritimePipeline"
        assert wfs[0].source_catalog == "workflow-yaml"

    # Verify FastAPI REST endpoint serves both canonical artifacts with filtering
    app = create_app(curated_root)
    client = TestClient(app)

    resp_all = client.get("/api/v1/artifacts")
    assert resp_all.status_code == 200
    assert len(resp_all.json()) == 2

    resp_wf = client.get("/api/v1/artifacts", params={"artifact_type": "grdk_workflow"})
    assert resp_wf.status_code == 200
    assert [a["name"] for a in resp_wf.json()] == ["MaritimePipeline"]

    resp_tag = client.get("/api/v1/artifacts", params={"tag": ["modality:SAR"]})
    assert resp_tag.status_code == 200
    assert len(resp_tag.json()) == 1

    resp_one = client.get("/api/v1/artifacts/MaritimeDetector/2.0.0")
    assert resp_one.status_code == 200
    assert resp_one.json()["sha256_hash"] == wheel_sha

    resp_blob = client.get(f"/api/v1/download/{wheel_sha}")
    assert resp_blob.status_code == 200
    assert resp_blob.content == wheel_bytes

