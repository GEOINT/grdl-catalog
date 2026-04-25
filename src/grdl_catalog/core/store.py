"""
grdl_catalog.core.store — Immutable artifact blob storage.
"""

import abc
import hashlib
import shutil
from pathlib import Path
from typing import BinaryIO


class ComponentStore(abc.ABC):
    """Abstract base class for component artifact storage.

    **Concurrency Model**: Thread-safe. Implementations must ensure that
    concurrent `put` or `delete` operations for the same blob do not
    corrupt the store. Content-addressable storage inherently provides
    idempotency for `put`.
    """

    @abc.abstractmethod
    def put(self, stream: BinaryIO) -> str:
        """Store a blob and return its SHA256 hash."""
        pass

    @abc.abstractmethod
    def get(self, sha256_hash: str) -> Path | None:
        """Retrieve the path to a blob by its SHA256 hash."""
        pass

    @abc.abstractmethod
    def exists(self, sha256_hash: str) -> bool:
        """Check if a blob exists in the store."""
        pass

    @abc.abstractmethod
    def delete(self, sha256_hash: str) -> bool:
        """Remove a blob from the store."""
        pass


class ComponentFileStore(ComponentStore):
    """Filesystem-based content-addressable storage for component blobs.

    **Concurrency Model**: Thread-safe. Uses atomic filesystem renames
    for blob creation. Concurrent deletes are handled by standard
    filesystem semantics.
    """

    def __init__(self, root_dir: Path):
        self.root = Path(root_dir) / "blobs"
        self.root.mkdir(parents=True, exist_ok=True)

    def _get_path(self, sha256_hash: str) -> Path:
        """Calculate the storage path for a hash (2-level fan-out)."""
        return self.root / sha256_hash[0:2] / sha256_hash[2:4] / sha256_hash

    def put(self, stream: BinaryIO) -> str:
        """Store a blob from a stream, calculating hash on the fly."""
        sha256 = hashlib.sha256()

        # We need to buffer the stream to a temporary file first
        # to calculate hash and then move to final location.
        temp_path = self.root / f"upload_{hash(stream)}"
        temp_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            with open(temp_path, "wb") as f:
                while chunk := stream.read(8192):
                    sha256.update(chunk)
                    f.write(chunk)

            final_hash = sha256.hexdigest()
            final_path = self._get_path(final_hash)

            if final_path.exists():
                temp_path.unlink()
            else:
                final_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(temp_path), str(final_path))

            return final_hash
        except Exception:
            if temp_path.exists():
                temp_path.unlink()
            raise

    def get(self, sha256_hash: str) -> Path | None:
        path = self._get_path(sha256_hash)
        return path if path.exists() else None

    def exists(self, sha256_hash: str) -> bool:
        return self._get_path(sha256_hash).exists()

    def delete(self, sha256_hash: str) -> bool:
        path = self._get_path(sha256_hash)
        if path.exists():
            path.unlink()
            return True
        return False
