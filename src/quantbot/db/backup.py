"""Database + state backup.

SQLite uses the online backup API (safe while the web server or trader is
writing, WAL included). PostgreSQL deployments should schedule `pg_dump`
instead — see docs/07-ops-runbook.md. Retention keeps the newest N snapshots
per artifact so a cron'd `quantbot backup` never grows unbounded.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..settings import Settings
from ..state.store import FALLBACK_STATE_FILE

logger = logging.getLogger("quantbot.backup")


def _sqlite_path(database_url: str) -> Path:
    # sqlite:///relative.db or sqlite:////absolute/path.db
    _, _, raw = database_url.partition("///")
    return Path(raw)


def _prune(dest: Path, pattern: str, keep: int) -> list[str]:
    snapshots = sorted(dest.glob(pattern), key=lambda path: path.name, reverse=True)
    pruned = []
    for stale in snapshots[max(1, keep):]:
        stale.unlink()
        pruned.append(str(stale))
    return pruned


def create_backup(settings: Settings, dest: str = "backups", keep: int = 14) -> dict[str, Any]:
    """Snapshot the database (SQLite) and JSON state file into `dest`."""
    url = settings.database_url
    if not url.startswith("sqlite"):
        raise ValueError(
            "automatic backup covers SQLite only; for PostgreSQL schedule pg_dump "
            "(see docs/07-ops-runbook.md)"
        )

    db_path = _sqlite_path(url)
    if not db_path.exists():
        raise FileNotFoundError(f"database file not found: {db_path} (nothing to back up)")

    dest_dir = Path(dest)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    created: list[str] = []

    target = dest_dir / f"quantbot-{stamp}.db"
    source = sqlite3.connect(str(db_path))
    try:
        snapshot = sqlite3.connect(str(target))
        try:
            source.backup(snapshot)  # online-safe, consistent even mid-write
        finally:
            snapshot.close()
    finally:
        source.close()
    created.append(str(target))

    state_file = Path(FALLBACK_STATE_FILE)
    if state_file.exists():
        state_target = dest_dir / f"quantbot_state-{stamp}.json"
        shutil.copy2(state_file, state_target)
        created.append(str(state_target))

    pruned = _prune(dest_dir, "quantbot-*.db", keep) + _prune(dest_dir, "quantbot_state-*.json", keep)

    logger.info("backup complete: %d file(s) -> %s (%d pruned)", len(created), dest_dir, len(pruned))
    return {"created": created, "pruned": pruned, "dest": str(dest_dir), "keep": keep}
