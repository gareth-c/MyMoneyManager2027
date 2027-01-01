"""Backup, export and import of records kept in the database."""

import io
import shutil
import sqlite3
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from mymoney import data_archive, db, migration
from mymoney.ai_export_profile import load_profile
from mymoney.cash_model import CashAccount
from mymoney.cash_store import CashStore
from tests import v2_data
from web import create_app
from web.routes import settings


def _everything():
    return ({label: store().load_all() for label, store in migration.KINDS.values()},
            load_profile())


def _fill():
    """Records of every kind, arriving the way a real install's do."""
    v2_data.write()
    migration.migrate()
    return _everything()


def _fresh_install():
    shutil.rmtree("data")
    Path("data").mkdir()


def _zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    buffer.seek(0)
    return buffer


def _v2_zip(**changes):
    files = {f"data/{name}": body for name, body in v2_data.FILES.items()}
    files.update({f"data/{key.replace('_csv', '.csv')}": body for key, body in changes.items()})
    return _zip(files)


def _names(archive):
    with zipfile.ZipFile(archive) as opened:
        return set(opened.namelist())


def _add_account(owner="Extra"):
    CashStore().upsert(CashAccount(owner, "Bank", "EUR", Decimal("1"), Decimal("0"),
                                   date(2026, 1, 1)))


def test_an_export_is_csv_and_comes_back_exactly():
    before = _fill()

    exported = data_archive.create_export_zip()

    assert _names(exported) == {f"data/{name}" for name in v2_data.FILES}
    _fresh_install()
    exported.seek(0)
    success, message = data_archive.import_from_zip(exported)
    assert success, message
    assert _everything() == before


def test_a_version_2_zip_imports_into_a_fresh_install():
    success, message = data_archive.import_from_zip(_v2_zip())

    assert success, message
    records, profile = _everything()
    assert {label: len(found) for label, found in records.items()} == {
        "Investments": 2, "Future RSU grants": 1, "Cash accounts": 2, "Properties": 1,
        "Pensions": 1, "Users": 2}
    assert profile["fields"] == {"spend": "1000"}
    assert not list(Path("data").glob(".import-*"))


def test_only_the_files_in_the_zip_are_replaced():
    before = _fill()[0]
    header = v2_data.FILES["cash.csv"].splitlines()[0] + "\n"

    assert data_archive.import_from_zip(_zip({"data/cash.csv": header}))[0]

    after = _everything()[0]
    assert after.pop("Cash accounts") == []
    before.pop("Cash accounts")
    assert after == before


def test_a_backup_holds_the_database_and_restores_all_of_it():
    before = _fill()
    with db.connect():  # keeps recent writes in the write-ahead log
        _add_account("Kept")
        backup = data_archive.create_backup_zip()
    assert "data/mymoney.db" in _names(backup)
    assert not any(name.endswith(".csv") for name in _names(backup))
    _add_account("Added later")

    backup.seek(0)
    success, message = data_archive.import_from_zip(backup)

    assert success, message
    after = _everything()
    assert [c.owner for c in after[0]["Cash accounts"]] == ["Alex", "Alex", "Kept"]
    assert after[0]["Properties"] == before[0]["Properties"]
    assert after[1] == before[1]


@pytest.mark.parametrize("archive, why", [
    (_v2_zip(cash_csv=v2_data.FILES["cash.csv"].replace("2026-12-31", "soon")),
     "cash.csv line 2"),
    (_zip({"data/granted-rsus.csv": "ID,Owner\ng1,Alex\n"}), "granted-rsus.csv"),
    (_zip({"data/mymoney.db": b"not a database", "config/config.yaml": "a: 1\n"}), "database"),
    (_zip({"data/mymoney.db": b"", "config/config.yaml": "a: 1\n"}), "database"),
    (_zip({"data/mymoney.db": b"x", "data/cash.csv": "ID\n"}), "both"),
    (_zip({"config/config.yaml": "- not settings\n", "data/cash.csv": "ID\n"}), "config"),
])
def test_anything_wrong_changes_nothing(archive, why):
    before = _fill()
    archive.seek(0)

    success, message = data_archive.import_from_zip(archive)

    assert not success and why in message
    assert _everything() == before
    assert not Path("config/config.yaml").exists()
    assert not list(Path("data").glob(".import-*"))


def test_a_backup_with_an_unreadable_row_is_refused():
    before = _fill()
    damaged = Path("damaged.db")
    damaged.write_bytes(zipfile.ZipFile(data_archive.create_backup_zip()).read("data/mymoney.db"))
    conn = sqlite3.connect(damaged)
    conn.execute("UPDATE cash_accounts SET balance = 'lots'")
    conn.commit()
    conn.close()

    success, message = data_archive.import_from_zip(
        _zip({"data/mymoney.db": damaged.read_bytes()}))

    assert not success and "Cash accounts" in message
    assert _everything() == before


def test_the_settings_page_backs_up_exports_and_imports():
    Path("config/config.yaml").write_text("authentication:\n  enabled: false\n",
                                          encoding="utf-8")
    client = create_app().test_client()
    _add_account()

    success, message, filename = settings._create_backup()
    assert success, message
    backup = Path("data/backups") / filename
    assert backup.stat().st_mode & 0o777 == 0o600

    exported = client.get("/settings/export")
    assert "data/cash.csv" in _names(io.BytesIO(exported.data))

    CashStore().delete(CashStore().load_all()[0].id)
    page = client.get("/settings").get_data(as_text=True)
    token = page.split('name="csrf_token" value="')[1].split('"')[0]
    done = client.post("/settings/import", follow_redirects=True, data={
        "csrf_token": token, "import_file": (io.BytesIO(backup.read_bytes()), filename)})

    assert "imported successfully" in done.get_data(as_text=True)
    assert [c.owner for c in CashStore().load_all()] == ["Extra"]
