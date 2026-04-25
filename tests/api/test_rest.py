import httpx
import pytest

from grdl_catalog.core.models import WalEntry


@pytest.mark.anyio
async def test_list_components_empty(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/api/v1/components")
        assert response.status_code == 200
        assert response.json() == []


@pytest.mark.anyio
async def test_publish_and_retrieve(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Publish via REST
        files = {"artifact": ("test.whl", b"content")}
        data = {
            "component_id": "rest.comp",
            "version": "1.2.3",
            "name": "REST Comp",
            "description": "REST Desc",
            "category": "test",
        }
        # Simulate PKI auth via header
        headers = {"X-Client-Cert-Subject": "CN=test-user"}

        response = await client.post(
            "/api/v1/publish", data=data, files=files, headers=headers
        )
        assert response.status_code == 200
        comp_data = response.json()
        assert comp_data["cid"] == "rest.comp"

        # Retrieve metadata
        response = await client.get("/api/v1/components/rest.comp")
        assert response.status_code == 200
        assert response.json()["cid"] == "rest.comp"

        # Download artifact
        sha256 = comp_data["vers"]["1.2.3"]["hash"]
        response = await client.get(f"/api/v1/download/{sha256}")
        assert response.status_code == 200
        assert response.content == b"content"


@pytest.mark.anyio
async def test_publish_unauthorized(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        files = {"artifact": ("test.whl", b"content")}
        data = {
            "component_id": "fail",
            "version": "1.0",
            "name": "N",
            "description": "D",
            "category": "C",
        }

        # No auth header
        response = await client.post("/api/v1/publish", data=data, files=files)
        assert response.status_code == 403


@pytest.mark.anyio
async def test_sync_changes(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Publish something first
        headers = {"X-Client-Cert-Subject": "CN=test-user"}
        await client.post(
            "/api/v1/publish",
            data={
                "component_id": "sync.me",
                "version": "1.0",
                "name": "N",
                "description": "D",
                "category": "C",
            },
            files={"artifact": ("a.whl", b"c")},
            headers=headers,
        )

        response = await client.get("/api/v1/sync/changes?since=2000-01-01T00:00:00")
        assert response.status_code == 200
        changes = response.json()
        assert len(changes) >= 1


@pytest.mark.anyio
async def test_websocket_sync(app):
    from fastapi.testclient import TestClient

    # TestClient's websocket_connect is still the easiest way to test WS in FastAPI
    # but we need to run it in a thread-safe way or use the async context correctly.
    # Actually, TestClient handles the loop bridge. The issue was anyio.fail_after.

    client = TestClient(app)
    with client.websocket_connect("/ws/sync") as websocket:
        # Publish via REST to trigger broadcast
        headers = {"X-Client-Cert-Subject": "CN=test-user"}
        data = {
            "component_id": "ws.comp",
            "version": "1.0",
            "name": "N",
            "description": "D",
            "category": "C",
        }
        files = {"artifact": ("ws.whl", b"ws-content")}

        client.post("/api/v1/publish", data=data, files=files, headers=headers)

        # Receive broadcast - synchronous receive_text() in TestClient
        message = websocket.receive_text()
        entry = WalEntry.model_validate_json(message)
        assert entry.component_id == "ws.comp"
        assert entry.version == "1.0"


@pytest.mark.anyio
async def test_yank_rest(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"X-Client-Cert-Subject": "CN=test-user"}
        # Publish first
        await client.post(
            "/api/v1/publish",
            data={
                "component_id": "yank.me",
                "version": "1.0",
                "name": "N",
                "description": "D",
                "category": "C",
            },
            files={"artifact": ("a.whl", b"c")},
            headers=headers,
        )

        # Yank version
        response = await client.delete(
            "/api/v1/components/yank.me?version=1.0", headers=headers
        )
        assert response.status_code == 200
        assert response.json()["status"] == "yanked"

        # Yank entire component
        response = await client.delete("/api/v1/components/yank.me", headers=headers)
        assert response.status_code == 200

        # Verify 404
        response = await client.get("/api/v1/components/yank.me")
        assert response.status_code == 404
