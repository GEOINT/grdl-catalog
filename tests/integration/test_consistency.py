import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from grdl_catalog.cli.main import main
from grdl_catalog.core.manager import CatalogManager
from grdl_catalog.server.app import create_app


@pytest.mark.asyncio
async def test_cross_interface_consistency(catalog_root):
    # 1. Initialize and Publish via CLI
    runner = CliRunner()
    runner.invoke(main, ["init", str(catalog_root)])

    artifact_path = catalog_root / "test_artifact.whl"
    artifact_path.write_text("consistency check content")

    runner.invoke(
        main,
        [
            "publish",
            "--root",
            str(catalog_root),
            "interface.comp",
            "1.0.0",
            str(artifact_path),
            "--name",
            "Consistent",
            "--description",
            "Desc",
            "--category",
            "test",
        ],
    )

    # 2. Verify via REST API directly (TestClient)
    app = create_app(catalog_root)
    with TestClient(app) as client:
        response = client.get("/api/v1/components/interface.comp")
        assert response.status_code == 200
        rest_data = response.json()
        assert rest_data["cid"] == "interface.comp"
        sha256 = rest_data["vers"]["1.0.0"]["hash"]

    # 3. Verify via Core Manager (Consistency check)
    manager = CatalogManager(catalog_root)
    comp = manager.index.get_component("interface.comp")
    assert comp is not None
    assert comp.versions["1.0.0"].sha256_hash == sha256

    # Check download path consistency
    path = manager.get_artifact_path(sha256)
    assert path.exists()
    assert path.read_text() == "consistency check content"
