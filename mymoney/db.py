"""The version 3 SQLite database: connections, transactions and numbered schema steps.

Opening a database creates it, and a missing data/mymoney.db is what will tell the
app that CSV data still needs migrating. So nothing should open it before then.

Money and share counts are TEXT, because REAL would round them. Dates are ISO text
and blank optional fields are NULL.
"""

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DB_PATH = Path("data/mymoney.db")
BUSY_TIMEOUT_SECONDS = 10
_RETRY_PAUSE_SECONDS = 0.05
_CREATE_LOCK = threading.Lock()
# Version 2 files, beside the database, whose records have to be migrated into it.
_CSV_FILES = ("assets.csv", "cash.csv", "properties.csv", "pensions.csv",
              "future-rsus.csv", "granted-rsus.csv", "users.csv")

# One tuple of statements per schema version. Add a step; never edit a released one.
SCHEMA_STEPS = (
    (
        """CREATE TABLE assets (
            id TEXT NOT NULL PRIMARY KEY,
            date TEXT NOT NULL,
            description TEXT NOT NULL,
            symbol TEXT NOT NULL,
            exchange TEXT NOT NULL,
            platform TEXT NOT NULL,
            shares TEXT NOT NULL,
            purchase_price TEXT NOT NULL,
            currency TEXT NOT NULL,
            type TEXT NOT NULL,
            owner TEXT NOT NULL,
            isin TEXT
        ) STRICT""",
        """CREATE TABLE future_rsus (
            id TEXT NOT NULL PRIMARY KEY,
            grant_date TEXT NOT NULL,
            description TEXT NOT NULL,
            symbol TEXT NOT NULL,
            exchange TEXT NOT NULL,
            platform TEXT NOT NULL,
            shares TEXT NOT NULL,
            grant_price TEXT NOT NULL,
            vesting_date TEXT NOT NULL,
            currency TEXT NOT NULL,
            owner TEXT NOT NULL
        ) STRICT""",
        """CREATE TABLE cash_accounts (
            id TEXT NOT NULL PRIMARY KEY,
            owner TEXT NOT NULL,
            institution TEXT NOT NULL,
            currency TEXT NOT NULL,
            balance TEXT NOT NULL,
            apr TEXT NOT NULL,
            date_updated TEXT NOT NULL,
            account_type TEXT NOT NULL,
            maturity_date TEXT,
            country TEXT,
            withholding TEXT,
            guarantee TEXT
        ) STRICT""",
        """CREATE TABLE properties (
            id TEXT NOT NULL PRIMARY KEY,
            property_name TEXT NOT NULL,
            purchase_date TEXT NOT NULL,
            purchase_price TEXT NOT NULL,
            current_value TEXT NOT NULL,
            currency TEXT NOT NULL,
            use TEXT,
            mortgage TEXT,
            mortgage_rate TEXT,
            rental_income TEXT,
            valuation TEXT
        ) STRICT""",
        """CREATE TABLE property_owners (
            property_id TEXT NOT NULL REFERENCES properties (id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            owner TEXT NOT NULL,
            PRIMARY KEY (property_id, position)
        ) STRICT""",
        """CREATE TABLE pensions (
            id TEXT NOT NULL PRIMARY KEY,
            provider TEXT NOT NULL,
            owner TEXT NOT NULL,
            pot_value TEXT NOT NULL,
            currency TEXT NOT NULL,
            start_date TEXT NOT NULL,
            annual_contribution TEXT NOT NULL,
            notes TEXT,
            pension_type TEXT,
            equity_pct TEXT,
            bond_pct TEXT,
            cash_pct TEXT,
            funds TEXT,
            employer_contribution TEXT
        ) STRICT""",
        # Users have no ID of their own; the number only keeps their order.
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            date_of_birth TEXT NOT NULL,
            retirement_age INTEGER NOT NULL,
            role TEXT NOT NULL,
            residence TEXT,
            tax_rate TEXT,
            salary TEXT,
            employer TEXT,
            risk TEXT,
            trading_window TEXT
        ) STRICT""",
        """CREATE TABLE settings_json (
            name TEXT NOT NULL PRIMARY KEY,
            value TEXT NOT NULL
        ) STRICT""",
    ),
)


class SchemaError(RuntimeError):
    """The database cannot be used by this version of the app."""


class MigrationNeeded(SchemaError):
    """Version 2 records exist that are not in a database yet."""


def needs_migration(path: Path = DB_PATH) -> bool:
    """Return True if version 2 records wait beside a database not yet created."""
    path = Path(path)
    if path.exists():
        return False
    for name in _CSV_FILES:
        csv_file = path.parent / name
        if not csv_file.exists():
            continue
        with open(csv_file, "r", encoding="utf-8", errors="replace") as handle:
            lines = [line for line in handle if line.strip()]
        if len(lines) > 1:  # more than the header
            return True
    return False


def _refuse_to_skip_migration(path: Path) -> None:
    """Stop the main database being created while CSV records wait beside it."""
    if path.name == DB_PATH.name and needs_migration(path):
        raise MigrationNeeded(
            f"Version 2 data in {path.parent} has not been migrated. "
            "Open the app to migrate it."
        )


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run the block as one write, undone completely if it raises.

    The write lock is taken at the start, so what the block reads cannot change
    before it writes.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")


def _create_private(path: Path) -> None:
    """Create a missing database file readable only by its owner.

    An existing file is never opened here: closing any handle on it would drop the
    locks that other connections in this process hold.
    """
    with _CREATE_LOCK:  # no thread may connect before the new handle is closed
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            return
        os.close(handle)


def _use_wal(conn: sqlite3.Connection) -> None:
    """Turn on write-ahead logging, waiting for other processes doing the same.

    SQLite can report "locked" here at once, without applying the busy timeout.
    """
    deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(_RETRY_PAUSE_SECONDS)


def _version(conn: sqlite3.Connection) -> int:
    """Return the number of schema steps already applied."""
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _upgrade(conn: sqlite3.Connection) -> None:
    """Apply any schema steps the database does not have yet."""
    latest = len(SCHEMA_STEPS)
    if _version(conn) == latest:
        return
    with transaction(conn):
        current = _version(conn)  # another process may have upgraded while we waited
        if current > latest:
            raise SchemaError(
                f"The database is at version {current}, newer than this app ({latest}). "
                "Run a newer release."
            )
        for step in SCHEMA_STEPS[current:]:
            for statement in step:
                conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {latest}")


@contextmanager
def connect(path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Open the database, creating or upgrading it, and close it afterwards.

    Each statement is saved as it runs; use transaction() to group several.
    """
    path = Path(path)
    _refuse_to_skip_migration(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _create_private(path)  # it holds financial records; SQLite's side files copy them
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        _use_wal(conn)
        conn.execute("PRAGMA foreign_keys = ON")
        _upgrade(conn)
        yield conn
    finally:
        conn.close()
