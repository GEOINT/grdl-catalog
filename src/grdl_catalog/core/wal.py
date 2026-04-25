"""
grdl_catalog.core.wal — Date-partitioned Write-Ahead Log for catalog mutations.
"""

import threading
from datetime import datetime
from pathlib import Path

from grdl_catalog.core.models import WalEntry


class ChangeLog:
    """Append-only log for tracking all catalog changes.

    **Concurrency Model**: Thread-safe. Uses an internal lock to
    serialize appends. Concurrent reads (queries) are allowed and
    reflect the state of the log files on disk at the time of read.
    """

    def __init__(self, root_dir: Path):
        self.root = Path(root_dir) / "wal"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _get_log_path(self, timestamp: datetime | None = None) -> Path:
        """Return the path to the log file for a given timestamp (default today)."""
        dt = timestamp or datetime.utcnow()
        return self.root / f"{dt.strftime('%Y-%m-%d')}.log"

    def append(self, entry: WalEntry) -> None:
        """Append a new entry to the current log file."""
        with self._lock:
            log_path = self._get_log_path(entry.timestamp)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(entry.model_dump_json() + "\n")

    def query(self, since: datetime) -> list[WalEntry]:
        """Retrieve all log entries since a specific timestamp."""
        if since.tzinfo is None:
            from datetime import UTC

            since = since.replace(tzinfo=UTC)

        entries = []
        # Find all log files that could contain entries since 'since'
        # We'll just list all files in wal/ and sort by name (date)
        log_files = sorted(list(self.root.glob("*.log")))

        since_date_str = since.strftime("%Y-%m-%d")

        for log_file in log_files:
            if log_file.stem >= since_date_str:
                with open(log_file, encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        entry = WalEntry.model_validate_json(line)
                        if entry.timestamp >= since:
                            entries.append(entry)

        return sorted(entries, key=lambda x: x.timestamp)
