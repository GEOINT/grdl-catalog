import io

import pytest
from fastapi.testclient import TestClient

from grdl_catalog.core.manager import CatalogManager
from grdl_catalog.server.app import create_app


@pytest.fixture
def catalog_root(tmp_path):
    root = tmp_path / "catalog"
    root.mkdir()
    return root


@pytest.fixture
def manager(catalog_root):
    return CatalogManager(catalog_root)


@pytest.fixture
def app(catalog_root):
    return create_app(catalog_root)


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def sample_artifact():
    return io.BytesIO(b"dummy artifact content")


@pytest.fixture
def published_component(manager, sample_artifact):
    return manager.publish(
        component_id="test.component",
        version="1.0.0",
        stream=sample_artifact,
        name="Test Component",
        description="A test component",
        category="test",
    )
