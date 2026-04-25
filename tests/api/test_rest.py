from grdl_catalog.core.models import WalEntry


def test_list_components_empty(client):
    response = client.get("/api/v1/components")
    assert response.status_code == 200
    assert response.json() == []


def test_publish_and_retrieve(client):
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

    response = client.post("/api/v1/publish", data=data, files=files, headers=headers)
    assert response.status_code == 200
    comp_data = response.json()
    assert comp_data["cid"] == "rest.comp"

    # Retrieve metadata
    response = client.get("/api/v1/components/rest.comp")
    assert response.status_code == 200
    assert response.json()["cid"] == "rest.comp"

    # Download artifact
    sha256 = comp_data["vers"]["1.2.3"]["hash"]
    response = client.get(f"/api/v1/download/{sha256}")
    assert response.status_code == 200
    assert response.content == b"content"


def test_publish_unauthorized(client):
    files = {"artifact": ("test.whl", b"content")}
    data = {
        "component_id": "fail",
        "version": "1.0",
        "name": "N",
        "description": "D",
        "category": "C",
    }

    # No auth header
    response = client.post("/api/v1/publish", data=data, files=files)
    assert response.status_code == 403


def test_sync_changes(client):
    # Publish something first
    headers = {"X-Client-Cert-Subject": "CN=test-user"}
    client.post(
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

    response = client.get("/api/v1/sync/changes?since=2000-01-01T00:00:00")
    assert response.status_code == 200
    changes = response.json()
    assert len(changes) >= 1


def test_websocket_sync(client):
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

        # Receive broadcast
        message = websocket.receive_text()
        entry = WalEntry.model_validate_json(message)
        assert entry.component_id == "ws.comp"
        assert entry.version == "1.0"


def test_yank_rest(client):
    headers = {"X-Client-Cert-Subject": "CN=test-user"}
    # Publish first
    client.post(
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
    response = client.delete("/api/v1/components/yank.me?version=1.0", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "yanked"

    # Yank entire component
    response = client.delete("/api/v1/components/yank.me", headers=headers)
    assert response.status_code == 200

    # Verify 404
    response = client.get("/api/v1/components/yank.me")
    assert response.status_code == 404
