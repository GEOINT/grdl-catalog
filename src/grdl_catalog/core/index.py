"""
grdl_catalog.core.index — YAML-backed component metadata index.
"""

import abc
import threading
from pathlib import Path

import yaml

from grdl_catalog.core.models import Component


class IndexStore(abc.ABC):
    """Abstract base class for component metadata indexing.

    **Concurrency Model**: Implementation dependent. See concrete classes.
    """

    @abc.abstractmethod
    def add_component(self, component: Component) -> None:
        """Add or update a component in the index."""
        pass

    @abc.abstractmethod
    def get_component(self, component_id: str) -> Component | None:
        """Retrieve a component by its ID."""
        pass

    @abc.abstractmethod
    def list_components(self) -> list[Component]:
        """List all components in the index."""
        pass

    @abc.abstractmethod
    def delete_component(self, component_id: str) -> bool:
        """Remove a component from the index."""
        pass


class YamlIndexStore(IndexStore):
    """YAML-file-backed index for component metadata.

    **Concurrency Model**: Thread-safe. Uses an internal re-entrant lock
    to protect the in-memory cache and serialize writes to disk.
    Isolation: Read-Committed.
    """

    def __init__(self, root_dir: Path):
        self._path = Path(root_dir) / "catalog.yaml"
        self._root = Path(root_dir)
        self._root.mkdir(parents=True, exist_ok=True)
        self._components: dict[str, Component] = {}
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        """Load the index from disk."""
        if not self._path.exists():
            return

        with open(self._path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
            if not data or "components" not in data:
                return

            for cid, cdata in data["components"].items():
                self._components[cid] = Component(**cdata)

    def _save(self) -> None:
        """Save the index to disk."""
        data = {
            "catalog_meta": {"format_version": 1, "type": "grdl-catalog-index"},
            "components": {cid: c.model_dump() for cid, c in self._components.items()},
        }
        with open(self._path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, sort_keys=False)

    def add_component(self, component: Component) -> None:
        with self._lock:
            self._components[component.component_id] = component
            self._save()

    def get_component(self, component_id: str) -> Component | None:
        with self._lock:
            return self._components.get(component_id)

    def list_components(self) -> list[Component]:
        with self._lock:
            return list(self._components.values())

    def delete_component(self, component_id: str) -> bool:
        with self._lock:
            if component_id in self._components:
                del self._components[component_id]
                self._save()
                return True
            return False
