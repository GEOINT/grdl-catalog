# grdl-catalog

Decentralized artifact catalog for the GRDL ecosystem.

## Features

- **Filesystem & Web Backends:** Serve catalogs from a local directory or via a REST API.
- **REST Kernel:** FastAPI-based kernel for discovery, metadata retrieval, and artifact downloads.
- **Write-Ahead Log (WAL):** Date-partitioned, append-only log tracking all mutations for efficient syncing.
- **Synchronization:** Real-time push (WebSockets) and scheduled pull (REST) synchronization between catalogs.
- **Sneakernet Support:** Compressed bundle export/import for air-gapped environments.
- **PKI Authentication:** Optional client-certificate verification for mutation operations.
- **Immutable Versioning:** Artifacts are content-addressed via SHA256 hashes.

## Installation

```bash
pip install -e .
```

## Quickstart

### Initialize a Local Catalog
```bash
grdl-catalog init ./my-catalog
```

### Start the Catalog Server
```bash
grdl-catalog serve --root ./my-catalog --port 8000
```

### Publish a Component
```bash
grdl-catalog publish --root ./my-catalog \
  "karen.detectors.sn4" "1.0.0" "./my_detector.whl" \
  --name "SN4 Detector" --description "Building detector" --category "detection"
```

## API Usage

```python
from grdl_catalog.client import CatalogClient

client = CatalogClient("http://localhost:8000")
components = await client.list_components()
```

## Synchronization

`grdl-catalog` supports multi-tier mirroring. A downstream catalog can track one or more upstream catalogs by monitoring their WAL.

1. **REST Sync:** Periodically polling `/api/v1/sync/changes?since=...`.
2. **WebSocket Sync:** Connecting to `/ws/sync` for immediate mutation notifications.
