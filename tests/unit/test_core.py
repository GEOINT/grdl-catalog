import hashlib
import io
from datetime import UTC, datetime

import pytest

from grdl_catalog.core.index import YamlIndexStore
from grdl_catalog.core.models import Component, WalAction, WalEntry
from grdl_catalog.core.store import ComponentFileStore
from grdl_catalog.core.wal import ChangeLog


def test_file_store(tmp_path):
    store = ComponentFileStore(tmp_path)
    content = b"hello world"
    expected_hash = hashlib.sha256(content).hexdigest()

    # Put
    h = store.put(io.BytesIO(content))
    assert h == expected_hash
    assert store.exists(h)

    # Get
    path = store.get(h)
    assert path.exists()
    assert path.read_bytes() == content

    # Delete
    assert store.delete(h)
    assert not store.exists(h)


def test_yaml_index(tmp_path):
    index = YamlIndexStore(tmp_path)
    comp = Component(
        component_id="comp.1",
        name="Comp 1",
        description="Desc",
        category="cat",
        latest_version="1.0.0",
    )

    index.add_component(comp)

    # Reload from disk
    index2 = YamlIndexStore(tmp_path)
    retrieved = index2.get_component("comp.1")
    assert retrieved is not None
    assert retrieved.name == "Comp 1"

    # List
    comps = index2.list_components()
    assert len(comps) == 1

    # Delete
    assert index2.delete_component("comp.1")
    assert index2.get_component("comp.1") is None


def test_changelog(tmp_path):
    wal = ChangeLog(tmp_path)
    entry = WalEntry(
        action=WalAction.PUBLISH,
        component_id="c.1",
        version="1.0.0",
        sha256_hash="abc",
        ts=datetime.now(UTC),
    )

    wal.append(entry)

    # Query
    entries = wal.query(datetime(2000, 1, 1))
    assert len(entries) == 1
    assert entries[0].component_id == "c.1"
    assert entries[0].sha256_hash == "abc"


def test_catalog_manager_publish(manager, sample_artifact):
    comp = manager.publish(
        component_id="test.1",
        version="1.0.0",
        stream=sample_artifact,
        name="Test",
        description="Desc",
        category="cat",
    )

    assert comp.component_id == "test.1"
    assert "1.0.0" in comp.versions
    assert manager.store.exists(comp.versions["1.0.0"].sha256_hash)

    # Check WAL
    changes = manager.get_changes(datetime(2000, 1, 1))
    assert len(changes) == 1
    assert changes[0].action == WalAction.PUBLISH


def test_catalog_manager_yank(manager, published_component):
    cid = published_component.component_id

    # Yank version
    assert manager.yank(cid, version="1.0.0")
    comp = manager.index.get_component(cid)
    assert "1.0.0" not in comp.versions

    # Yank entire component
    assert manager.yank(cid)
    assert manager.index.get_component(cid) is None

    # Check WAL has 3 entries: 1 publish + 2 yanks
    changes = manager.get_changes(datetime(2000, 1, 1))
    assert len(changes) == 3
    assert changes[1].action == WalAction.YANK
    assert changes[2].action == WalAction.YANK


def test_catalog_manager_yank_nonexistent(manager):
    assert not manager.yank("nonexistent")
    assert not manager.yank("nonexistent", version="1.0.0")


def test_catalog_manager_publish_invalid(manager, sample_artifact):
    with pytest.raises(ValueError, match="requires name, description, and category"):
        manager.publish("new.comp", "1.0.0", sample_artifact)


def test_sneakernet_export_import(manager, published_component, tmp_path):
    from grdl_catalog.core.sneakernet import export_bundle, import_bundle

    bundle_path = tmp_path / "bundle.tar.gz"

    # Export
    count = export_bundle(manager, bundle_path)
    assert count == 1
    assert bundle_path.exists()

    # Import into a new manager
    new_root = tmp_path / "new_cat"
    from grdl_catalog.core.manager import CatalogManager

    new_manager = CatalogManager(new_root)

    import_count = import_bundle(new_manager, bundle_path)
    assert import_count == 1
    # Check that blob was imported
    sha256 = published_component.versions["1.0.0"].sha256_hash
    assert new_manager.store.exists(sha256)
