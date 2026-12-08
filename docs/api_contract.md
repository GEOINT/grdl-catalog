# `grdl-catalog` API & Curation Contract

This document defines the server-side HTTP/WebSocket wire protocol, sneakernet bundle format, and upstream curation schema implemented by `grdl-catalog` against the canonical `grdl.catalog` contracts.

---

## 1. REST Endpoints (`/api/v1`)

### Canonical Artifact Endpoints (used by `grdl_rt.catalog.RemoteArtifactCatalog`)
- **`GET /api/v1/artifacts`**
  - Optional query parameters:
    - `q` (`str`): case-insensitive substring match against `name`, `description`, `processor_class`.
    - `artifact_type` (`str`): exact filter (e.g., `grdl_processor`, `grdk_workflow`).
    - `tag` (`list[str]`, repeatable): `key:value` filters (AND logic across all provided tags).
  - Response: `200 OK`, JSON array of `grdl.catalog.Artifact.to_dict()` objects.
- **`GET /api/v1/artifacts/{name}/{version}`**
  - Response: `200 OK` with `Artifact` JSON object, or `404 Not Found`.
- **`POST /api/v1/artifacts`** *(PKI authenticated via `authorize_mutation`)*
  - Body: JSON object matching `Artifact.to_dict()`.
  - Response: `200 OK` with persisted `Artifact` JSON object (including assigned `id` and `published_at`).

### Component Endpoints (Legacy / CLI Compatibility)
- **`GET /api/v1/components`**
  - Optional query parameters: `q`, `tag`, `modality`.
  - Response: `200 OK`, JSON array of `Component` objects.
- **`GET /api/v1/components/{component_id}`**
  - Response: `200 OK` (`Component`) or `404 Not Found`.
- **`POST /api/v1/publish`** *(PKI authenticated)* — Multipart form upload (`component_id`, `version`, `artifact`, optional metadata).
- **`DELETE /api/v1/components/{component_id}?version=<ver>`** *(PKI authenticated)* — Yanks a single version or the entire component (`ver="*"` in WAL).

### Blob & Sync Endpoints
- **`GET /api/v1/download/{sha256_hash}`** — Streams the immutable blob from `blobs/<xx>/<yy>/<sha256>`.
- **`GET /api/v1/sync/changes?since=<ISO-8601>`** — Returns `WalEntry` records with `timestamp >= since`.
- **`WS /ws/sync`** — Pushes serialized `WalEntry` JSON frames in real time on `publish` / `yank`.

---

## 2. Authentication

Mutation endpoints (`POST /api/v1/artifacts`, `POST /api/v1/publish`, `DELETE /api/v1/components/{id}`) require mutual-TLS client-certificate subject verification (`X-Client-Cert-Subject` or TLS peer certificate via `authorize_mutation`).

---

## 3. Sneakernet Bundle Format (`.tar.gz`)

- `manifest.json`: JSON array of aliased `WalEntry` objects (`ts`, `act`, `cid`, `ver`, `hash`, `meta`).
  - For canonical `Artifact` entries, `meta` holds the full `Artifact.to_dict()` payload.
- `blobs/<sha256>`: Content-addressed artifact blobs referenced by `hash` in `manifest.json`.
- `import_bundle()` preserves manifest `sha256` digests without re-hashing empty streams and replays both `publish` and `yank` actions.

---

## 4. Upstream Curation (`sources.yaml`)

Used by `CatalogCurator.from_yaml_config` and `grdl-catalog curate --root <dir> --config <sources.yaml>`:

```yaml
sources:
  - name: enclave-sar
    source_type: filesystem       # filesystem | yaml | remote_http | entry_points
    uri: /mnt/enclave_catalog
    priority: 10                  # lower number wins on (name, version) conflicts
    allow_types: [grdl_processor, grdk_workflow]
    deny_names: [DeprecatedDetector]
    allow_tags:
      modality: SAR

  - name: upstream-hub
    source_type: remote_http
    uri: https://catalog.example.mil
    priority: 50

  - name: local-installed-packages
    source_type: entry_points     # discovers grdl.catalogs Python entry points
    priority: 100
```

