"""
Dedicated SQLite response cache for external genomic APIs.

Stored in dataset/processed/external_cache.db so that the existing core
project databases (variants.db, annotations.db, prioritization.db) remain
strictly read-only and unmodified.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_CACHE_DB = os.path.join(PROJECT_ROOT, "dataset", "processed", "external_cache.db")
DEFAULT_TTL_SECONDS = 7 * 24 * 3600  # 7 days

_INIT_LOCK = threading.Lock()
_INITIALIZED_PATHS: set[str] = set()


def _connect(db_path: str = DEFAULT_CACHE_DB) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    if db_path not in _INITIALIZED_PATHS:
        with _INIT_LOCK:
            if db_path not in _INITIALIZED_PATHS:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS external_cache (
                        service TEXT NOT NULL,
                        cache_key TEXT NOT NULL,
                        assembly TEXT NOT NULL,
                        status TEXT NOT NULL,
                        source_version TEXT,
                        retrieved_at_utc TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        PRIMARY KEY (service, cache_key, assembly)
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_extcache_time "
                    "ON external_cache(retrieved_at_utc)"
                )
                conn.commit()
                _INITIALIZED_PATHS.add(db_path)
    return conn


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_cached(
    service: str,
    cache_key: str,
    assembly: str = "GRCh38",
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    db_path: str = DEFAULT_CACHE_DB,
) -> Optional[dict[str, Any]]:
    """
    Return cached payload if present and within TTL, else None.
    Only 'ok' and 'not_found' results are ever cached; transient errors are not.
    """
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT status, source_version, retrieved_at_utc, payload_json "
            "FROM external_cache WHERE service=? AND cache_key=? AND assembly=?",
            (service, cache_key, assembly),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None

    try:
        ts = datetime.fromisoformat(row["retrieved_at_utc"])
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - ts > timedelta(seconds=ttl_seconds):
            return None
    except ValueError:
        return None

    payload = json.loads(row["payload_json"])
    payload["cached"] = True
    payload["retrieved_at_utc"] = row["retrieved_at_utc"]
    if row["source_version"]:
        payload.setdefault("source_version", row["source_version"])
    return payload


def put_cached(
    service: str,
    cache_key: str,
    payload: dict[str, Any],
    assembly: str = "GRCh38",
    db_path: str = DEFAULT_CACHE_DB,
) -> dict[str, Any]:
    """
    Persist a successful ('ok' or 'not_found') external response in SQLite.
    Transient failures ('unavailable') are intentionally never cached.
    """
    status = payload.get("status", "ok")
    if status not in ("ok", "not_found"):
        return payload

    now = payload.get("retrieved_at_utc") or utc_now_iso()
    to_store = {k: v for k, v in payload.items() if k != "cached"}
    to_store["retrieved_at_utc"] = now

    conn = _connect(db_path)
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO external_cache
                (service, cache_key, assembly, status, source_version, retrieved_at_utc, payload_json)
            VALUES (?,?,?,?,?,?,?)
            """,
            (
                service,
                cache_key,
                assembly,
                status,
                payload.get("source_version"),
                now,
                json.dumps(to_store),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {**to_store, "cached": False}


def cache_stats(db_path: str = DEFAULT_CACHE_DB) -> dict[str, Any]:
    """Return summary counts per external service in external_cache.db."""
    if not os.path.exists(db_path):
        return {"database_present": False, "entries_total": 0, "by_service": {}}
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT service, status, COUNT(*) AS n, MAX(retrieved_at_utc) AS latest "
            "FROM external_cache GROUP BY service, status"
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM external_cache").fetchone()[0]
    finally:
        conn.close()

    by_service: dict[str, Any] = {}
    for r in rows:
        svc = by_service.setdefault(r["service"], {"total": 0, "by_status": {}, "latest_utc": None})
        svc["total"] += r["n"]
        svc["by_status"][r["status"]] = r["n"]
        if not svc["latest_utc"] or r["latest"] > svc["latest_utc"]:
            svc["latest_utc"] = r["latest"]

    return {
        "database_present": True,
        "database_size_bytes": os.path.getsize(db_path),
        "entries_total": total,
        "by_service": by_service,
    }
