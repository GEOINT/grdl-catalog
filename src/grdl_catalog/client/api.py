"""
grdl_catalog.client.api — Python client for remote grdl-catalog instances.
"""

from datetime import datetime
from pathlib import Path

import httpx

from grdl_catalog.core.models import Component, WalEntry


class CatalogClient:
    """Client for interacting with a remote grdl-catalog server."""

    def __init__(
        self, base_url: str, cert_path: Path | None = None, key_path: Path | None = None
    ):
        self.base_url = base_url.rstrip("/")
        self.api_url = f"{self.base_url}/api/v1"
        self.cert = (str(cert_path), str(key_path)) if cert_path and key_path else None

    async def list_components(self) -> list[Component]:
        """List all components on the remote catalog."""
        async with httpx.AsyncClient(cert=self.cert) as client:
            response = await client.get(f"{self.api_url}/components")
            response.raise_for_status()
            return [Component(**c) for c in response.json()]

    async def get_component(self, component_id: str) -> Component:
        """Get metadata for a specific component."""
        async with httpx.AsyncClient(cert=self.cert) as client:
            response = await client.get(f"{self.api_url}/components/{component_id}")
            response.raise_for_status()
            return Component(**response.json())

    async def download_artifact(self, sha256_hash: str, dest_path: Path) -> Path:
        """Download an artifact blob."""
        async with (
            httpx.AsyncClient(cert=self.cert) as client,
            client.stream("GET", f"{self.api_url}/download/{sha256_hash}") as response,
        ):
            response.raise_for_status()
            with open(dest_path, "wb") as f:
                async for chunk in response.aiter_bytes():
                    f.write(chunk)
        return dest_path

    async def query_changes(self, since: datetime) -> list[WalEntry]:
        """Query the remote WAL for changes since a timestamp."""
        async with httpx.AsyncClient(cert=self.cert) as client:
            params = {"since": since.isoformat()}
            response = await client.get(f"{self.api_url}/sync/changes", params=params)
            response.raise_for_status()
            return [WalEntry(**e) for e in response.json()]

    async def publish(
        self,
        component_id: str,
        version: str,
        artifact_path: Path,
        **metadata: str | list[str] | None,
    ) -> Component:
        """Publish a component to the remote catalog."""
        async with httpx.AsyncClient(cert=self.cert) as client:
            with open(artifact_path, "rb") as f:
                files = {"artifact": (artifact_path.name, f)}
                data = {
                    "component_id": component_id,
                    "version": version,
                    **{k: v for k, v in metadata.items() if v is not None},
                }
                response = await client.post(
                    f"{self.api_url}/publish", data=data, files=files
                )
                response.raise_for_status()
                return Component(**response.json())
