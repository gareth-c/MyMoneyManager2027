"""The SQLite layer: settings, schema steps, transactions and shared access."""

import multiprocessing
import sqlite3
from dataclasses import fields
from pathlib import Path

import pytest

from mymoney import db
from mymoney.cash_model import CashAccount
from mymoney.models import Asset, FutureRSU
from mymoney.pension_model import Pension
from mymoney.property_model import Property
from mymoney.user_model import User


def _columns(conn, table):
    return {row["name"]: row for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_asset(conn, asset_id, shares="1"):
    conn.execute(
        "INSERT INTO assets (id, date, description, symbol, exchange, platform, shares,"
        " purchase_price, currency, type, owner) VALUES (?, '2026-01-01', '', 'ABC', '',"
        " '', ?, '1', 'EUR', 'S', 'Alex')", (asset_id, shares))


def _write_rows(prefix):
    """Run in another process: open the database and add rows one at a time."""
    for number in range(20):
        with db.connect() as conn, db.transaction(conn):
            _add_asset(conn, f"{prefix}-{number}")


def test_connection_settings():
    with db.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10000
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.SCHEMA_STEPS)
    assert db.DB_PATH.stat().st_mode & 0o777 == 0o600


def test_connection_is_closed_afterwards():
    with db.connect() as conn:
        pass

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


@pytest.mark.parametrize("table, model", [
    ("assets", Asset), ("future_rsus", FutureRSU), ("cash_accounts", CashAccount),
    ("properties", Property), ("pensions", Pension), ("users", User),
])
def test_every_model_field_has_a_column(table, model):
    names = {"asset_type": "type", "owners": None}
    expected = {names.get(item.name, item.name) for item in fields(model)} - {None}

    with db.connect() as conn:
        columns = _columns(conn, table)

    assert expected <= set(columns)
    assert set(columns) - expected <= {"id"}


def test_no_column_could_round_money():
    with db.connect() as conn:
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")]
        types = {column["type"] for table in tables for column in _columns(conn, table).values()}

    assert types == {"TEXT", "INTEGER"}


def test_decimal_text_survives_unchanged():
    with db.connect() as conn:
        _add_asset(conn, "a", "0.100000000000000000001")

        assert conn.execute("SELECT shares FROM assets").fetchone()[0] == "0.100000000000000000001"


def test_ids_are_unique_and_required():
    with db.connect() as conn:
        _add_asset(conn, "a")
        with pytest.raises(sqlite3.IntegrityError):
            _add_asset(conn, "a")
        with pytest.raises(sqlite3.IntegrityError):
            _add_asset(conn, None)


def test_owners_follow_their_property():
    with db.connect() as conn:
        conn.execute("INSERT INTO properties (id, property_name, purchase_date,"
                     " purchase_price, current_value, currency)"
                     " VALUES ('p', 'Cabin', '2026-01-01', '1', '2', 'EUR')")
        for position, owner in enumerate(("Alex", "Sam")):
            conn.execute("INSERT INTO property_owners VALUES ('p', ?, ?)", (position, owner))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO property_owners VALUES ('missing', 0, 'Jo')")

        conn.execute("DELETE FROM properties")

        assert conn.execute("SELECT count(*) FROM property_owners").fetchone()[0] == 0


def test_failed_transaction_changes_nothing():
    with db.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError):
            with db.transaction(conn):
                _add_asset(conn, "a")
                _add_asset(conn, "a")

        assert conn.execute("SELECT count(*) FROM assets").fetchone()[0] == 0


def test_reopening_keeps_data():
    with db.connect() as conn:
        _add_asset(conn, "a")

    with db.connect() as conn:
        assert conn.execute("SELECT id FROM assets").fetchone()["id"] == "a"


def test_a_later_step_runs_once(monkeypatch):
    with db.connect() as conn:
        _add_asset(conn, "a")
    steps = db.SCHEMA_STEPS + (("ALTER TABLE assets ADD COLUMN note TEXT",),)
    monkeypatch.setattr(db, "SCHEMA_STEPS", steps)

    for _ in range(2):
        with db.connect() as conn:
            assert "note" in _columns(conn, "assets")
            assert conn.execute("PRAGMA user_version").fetchone()[0] == len(steps)
            assert conn.execute("SELECT count(*) FROM assets").fetchone()[0] == 1


def test_a_failing_step_leaves_the_previous_schema(monkeypatch):
    with db.connect():
        pass
    version = len(db.SCHEMA_STEPS)
    monkeypatch.setattr(db, "SCHEMA_STEPS", db.SCHEMA_STEPS + (
        ("CREATE TABLE extra (id TEXT)", "NOT SQL"),))

    with pytest.raises(sqlite3.OperationalError):
        with db.connect():
            pass

    with sqlite3.connect(db.DB_PATH) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == version
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'extra'").fetchall()


def test_database_from_a_newer_version_is_refused():
    with db.connect() as conn:
        conn.execute("PRAGMA user_version = 99")

    with pytest.raises(db.SchemaError):
        with db.connect():
            pass


def test_other_path_and_missing_folder():
    path = Path("elsewhere/new.db")

    with db.connect(path):
        assert path.exists()


def test_processes_creating_and_writing_together_keep_every_row():
    context = multiprocessing.get_context("spawn")
    workers = [context.Process(target=_write_rows, args=(name,)) for name in "abcd"]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=60)

    assert [worker.exitcode for worker in workers] == [0, 0, 0, 0]
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM assets").fetchone()[0] == 80


def test_an_existing_database_is_not_opened_outside_sqlite(monkeypatch):
    """Closing a plain handle on it would drop other connections' locks."""
    with db.connect():
        pass
    closed = []
    monkeypatch.setattr(db.os, "close", closed.append)

    with db.connect():
        pass

    assert not closed
