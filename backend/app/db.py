"""SQLite persistence for Redline GTM audits and their full history.

Uses the stdlib ``sqlite3`` module only. Each audit is stored as a JSON blob
(Pydantic ``model_dump_json``) keyed by ``audit_id``; every save also appends
a point-in-time snapshot to ``audit_history`` so the complete audit trail is
preserved.

The DDL below is SQLite-flavoured; a PostgreSQL-compatible variant is kept in
comments for future migration. If ``DATABASE_URL`` points at PostgreSQL the app
logs a warning and falls back to the default local SQLite file.

Test helpers
------------
- ``use_in_memory_db()`` switches to a fresh in-memory database.
- ``use_db_path(path)`` points persistence at a temporary SQLite file.
- ``reset_db()`` clears overrides and returns to settings-backed storage.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import get_settings
from .schemas import Audit, AuditHistoryEntry, AuditStage, utcnow

logger = logging.getLogger(__name__)

# PostgreSQL-compatible DDL (reference only; runtime uses sqlite3):
#
# CREATE TABLE IF NOT EXISTS audits (
#     audit_id   TEXT PRIMARY KEY,
#     stage      TEXT NOT NULL,
#     created_at TIMESTAMPTZ NOT NULL,
#     updated_at TIMESTAMPTZ NOT NULL,
#     data       JSONB NOT NULL
# );
#
# CREATE TABLE IF NOT EXISTS audit_history (
#     history_id BIGSERIAL PRIMARY KEY,
#     audit_id   TEXT NOT NULL REFERENCES audits(audit_id) ON DELETE CASCADE,
#     stage      TEXT NOT NULL,
#     event      TEXT NOT NULL,
#     created_at TIMESTAMPTZ NOT NULL,
#     snapshot   JSONB NOT NULL
# );
#
# CREATE INDEX IF NOT EXISTS idx_audit_history_audit_id
#     ON audit_history(audit_id, history_id);
# CREATE INDEX IF NOT EXISTS idx_audits_updated_at ON audits(updated_at);

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS audits (
    audit_id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    event TEXT NOT NULL,
    created_at TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    FOREIGN KEY (audit_id) REFERENCES audits(audit_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_audit_history_audit_id
    ON audit_history(audit_id, history_id);
CREATE INDEX IF NOT EXISTS idx_audits_updated_at
    ON audits(updated_at);
"""

_lock = threading.RLock()
_memory_conn: sqlite3.Connection | None = None
_path_override: Path | None = None
_warned_postgres = False


def _apply_pragmas(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")


def _close_memory_connection_locked() -> None:
    """Close the shared in-memory connection. Caller must hold ``_lock``."""
    global _memory_conn
    if _memory_conn is not None:
        try:
            _memory_conn.close()
        except sqlite3.Error:
            pass
        _memory_conn = None


def _create_memory_connection() -> None:
    """Create a fresh shared in-memory database. Caller must hold ``_lock``."""
    global _memory_conn
    _close_memory_connection_locked()
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    _apply_pragmas(conn)
    conn.executescript(_SCHEMA_SQL)
    conn.commit()
    _memory_conn = conn


def _configured_path() -> Path:
    global _warned_postgres
    if _path_override is not None:
        return _path_override
    settings = get_settings()
    if settings.database_url_is_postgres and not _warned_postgres:
        _warned_postgres = True
        logger.warning(
            "DATABASE_URL is PostgreSQL but this build persists with stdlib "
            "sqlite3; falling back to SQLite at %s.",
            settings.sqlite_path,
        )
    return settings.sqlite_path


def _open_connection() -> tuple[sqlite3.Connection, bool]:
    """Return ``(connection, owned)``. Caller must hold ``_lock``.

    When ``owned`` is True the caller must close the connection; shared
    in-memory connections stay open for the lifetime of the override.
    """
    if _memory_conn is not None:
        return _memory_conn, False
    settings = get_settings()
    if _path_override is None and settings.is_memory_database:
        _create_memory_connection()
        assert _memory_conn is not None
        return _memory_conn, False
    path = _configured_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=10.0)
    _apply_pragmas(conn)
    conn.executescript(_SCHEMA_SQL)
    return conn, True


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    """Serialized connection context: commits on success, rolls back on error."""
    with _lock:
        conn, owned = _open_connection()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            if owned:
                conn.close()


# ---------------------------------------------------------------------------
# Test / lifecycle helpers
# ---------------------------------------------------------------------------


def use_in_memory_db() -> None:
    """Switch persistence to a fresh in-memory SQLite database (tests).

    Calling this again discards all previously stored audits and history.
    """
    global _path_override
    with _lock:
        _path_override = None
        _create_memory_connection()


def use_db_path(path: str | Path) -> None:
    """Override the SQLite file path (tests) and ensure its schema exists."""
    global _path_override
    with _lock:
        _close_memory_connection_locked()
        _path_override = Path(path).expanduser()
        init_db()


def reset_db() -> None:
    """Drop test overrides/in-memory state and return to settings storage."""
    global _path_override, _warned_postgres
    with _lock:
        _path_override = None
        _warned_postgres = False
        _close_memory_connection_locked()


def init_db() -> None:
    """Create the SQLite schema if needed (idempotent; call on app startup)."""
    with _connection() as conn:
        conn.execute("SELECT 1").fetchone()


# ---------------------------------------------------------------------------
# Audit persistence
# ---------------------------------------------------------------------------


def save_audit(audit: Audit, *, event: str | None = None) -> Audit:
    """Insert or update an audit and append a history snapshot.

    ``updated_at`` is refreshed to the current UTC time; the input instance is
    not mutated. ``event`` labels the history entry (default ``"saved"``).
    Returns the stored ``Audit`` after a Pydantic JSON round-trip.
    """
    now = utcnow()
    stored = audit.model_copy(update={"updated_at": now})
    payload = stored.model_dump_json()
    history_event = (event or "saved").strip() or "saved"
    with _connection() as conn:
        conn.execute(
            """
            INSERT INTO audits (audit_id, stage, created_at, updated_at, data)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(audit_id) DO UPDATE SET
                stage = excluded.stage,
                updated_at = excluded.updated_at,
                data = excluded.data
            """,
            (
                stored.audit_id,
                stored.stage.value,
                stored.created_at.isoformat(),
                stored.updated_at.isoformat(),
                payload,
            ),
        )
        conn.execute(
            """
            INSERT INTO audit_history (audit_id, stage, event, created_at, snapshot)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                stored.audit_id,
                stored.stage.value,
                history_event,
                now.isoformat(),
                payload,
            ),
        )
    return Audit.model_validate_json(payload)


def get_audit(audit_id: str) -> Audit | None:
    """Return one audit by ID, or ``None`` when it does not exist."""
    with _connection() as conn:
        row = conn.execute(
            "SELECT data FROM audits WHERE audit_id = ?", (audit_id,)
        ).fetchone()
    if row is None:
        return None
    return Audit.model_validate_json(row["data"])


def list_audits(limit: int | None = None, offset: int = 0) -> list[Audit]:
    """Return stored audits ordered by ``updated_at`` descending (newest first)."""
    query = "SELECT data FROM audits ORDER BY updated_at DESC, audit_id ASC"
    params: list[object] = []
    if limit is not None:
        query += " LIMIT ? OFFSET ?"
        params = [limit, offset]
    elif offset:
        query += " LIMIT -1 OFFSET ?"
        params = [offset]
    with _connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [Audit.model_validate_json(row["data"]) for row in rows]


def delete_audit(audit_id: str) -> bool:
    """Delete an audit and its history; return True if an audit row was removed."""
    with _connection() as conn:
        cursor = conn.execute("DELETE FROM audits WHERE audit_id = ?", (audit_id,))
        deleted = cursor.rowcount > 0
        conn.execute("DELETE FROM audit_history WHERE audit_id = ?", (audit_id,))
    return deleted


def list_audit_history(audit_id: str) -> list[AuditHistoryEntry]:
    """Return the persisted snapshot history for one audit, oldest first."""
    with _connection() as conn:
        rows = conn.execute(
            """
            SELECT history_id, audit_id, stage, event, created_at, snapshot
            FROM audit_history
            WHERE audit_id = ?
            ORDER BY history_id ASC
            """,
            (audit_id,),
        ).fetchall()
    return [
        AuditHistoryEntry(
            history_id=row["history_id"],
            audit_id=row["audit_id"],
            stage=AuditStage(row["stage"]),
            event=row["event"],
            created_at=row["created_at"],
            snapshot=Audit.model_validate_json(row["snapshot"]),
        )
        for row in rows
    ]
