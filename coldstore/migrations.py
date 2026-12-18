"""Schema migrations for manager.db.

The schema version is stored in SQLite's `PRAGMA user_version`. On every start
Manager calls migrate(), which upgrades an older database step by step.

How to change the structure
  1. Write a function `def _vN(db): ...` that runs the SQL for the change.
  2. Append it to MIGRATIONS. Never edit or reorder a migration that has shipped.
  3. That is all. The version number is len(MIGRATIONS).

Rules
  - Use db.execute() only (never executescript: it commits mid-way).
  - Each migration runs inside one transaction together with the version bump,
    so a failed step leaves the database untouched.
  - Before upgrading an existing database, a copy is saved as manager.db.v<old>.bak.
  - Two processes may start at once. BEGIN IMMEDIATE lets only one migrate; the
    other re-reads the version afterwards and finds nothing to do.
  - A database newer than this code is refused, so an old MCP never damages
    a store that a newer MCP upgraded.
"""
import sqlite3
from pathlib import Path


class MigrationError(Exception):
    pass


def _v1(db):
    """Initial schema."""
    for stmt in (
        """CREATE TABLE IF NOT EXISTS items(
             key TEXT PRIMARY KEY, journal TEXT NOT NULL, recipe TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
             parent_kind TEXT CHECK(parent_kind IN ('item','meal')), parent_ref TEXT,
             filename TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, created REAL NOT NULL)""",
        "CREATE TABLE IF NOT EXISTS sparklings(key TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY(key, tag))",
        "CREATE TABLE IF NOT EXISTS meals(name TEXT PRIMARY KEY, note TEXT NOT NULL DEFAULT '', created REAL NOT NULL)",
        "CREATE TABLE IF NOT EXISTS meal_items(meal TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY(meal, key))",
        "CREATE INDEX IF NOT EXISTS i_parent ON items(parent_kind, parent_ref)",
        "CREATE INDEX IF NOT EXISTS i_journal ON items(journal)",
        "CREATE INDEX IF NOT EXISTS i_tag ON sparklings(tag)",
    ):
        db.execute(stmt)


# Append new migrations at the end. Example:
#   def _v2(db):
#       db.execute("ALTER TABLE items ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
MIGRATIONS = [_v1]


def version(db) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def _has_data_tables(db) -> bool:
    return db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] > 0


def _backup(db, db_path: Path, old: int):
    dest = db_path.with_name(f"{db_path.name}.v{old}.bak")
    out = sqlite3.connect(dest)
    try:
        db.backup(out)
    finally:
        out.close()


def migrate(db, db_path) -> dict:
    """Bring db up to the latest version. Returns {"from": n, "to": m}."""
    target = len(MIGRATIONS)
    start = version(db)
    if start > target:
        raise MigrationError(
            f"database is schema v{start} but this coldstore only knows v{target}; update the MCP server")
    if start == target:
        return {"from": start, "to": target}
    if _has_data_tables(db):
        _backup(db, Path(db_path), start)
    db.execute("BEGIN IMMEDIATE")
    try:
        cur = version(db)  # another process may have migrated while we waited
        if cur > target:
            raise MigrationError(f"database is schema v{cur}, newer than this coldstore (v{target})")
        for v in range(cur, target):
            MIGRATIONS[v](db)
        db.execute(f"PRAGMA user_version={target}")
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    return {"from": start, "to": target}
