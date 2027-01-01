"""Moving a version 2 data folder into the database."""

from decimal import Decimal
from pathlib import Path

import pytest

from mymoney import db, migration
from mymoney.ai_export_profile import load_profile
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.pension_store import PensionStore
from mymoney.property_store import PropertyStore
from mymoney.user_store import UserStore
from tests import v2_data


def _no_database():
    return not list(Path("data").glob("mymoney.db*"))


def test_everything_arrives_exactly():
    v2_data.write()

    result = migration.migrate()

    assert result.counts == {"Investments": 2, "Future RSU grants": 1, "Cash accounts": 2,
                             "Properties": 1, "Pensions": 1, "Users": 2}
    assets = DataStore().load_all()
    assert (assets[0].shares, assets[0].purchase_price, assets[0].symbol) == (
        Decimal("1.23456789"), Decimal("10.005"), "ABC")
    # Not rounded on the way in, and the duplicate account version 2 allowed is kept
    assert [c.balance for c in CashStore().load_all()] == [Decimal("1000.505"), Decimal("5")]
    assert PropertyStore().load_all()[0].owners == ["Alex", "Sam"]
    assert PensionStore().load_all()[0].notes == "Line one\nLine two"
    assert FutureRSUStore().load_all()[0].grant_price == Decimal("101.125")
    assert [u.name for u in UserStore().load_all()] == ["Alex", "Sam"]
    assert load_profile()["fields"] == {"spend": "1000"}
    assert ("Cash", "Alex", "EUR", Decimal("1005.505")) in result.totals
    assert db.DB_PATH.stat().st_mode & 0o777 == 0o600
    assert sorted(p.name for p in Path("data").glob("mymoney.db*")) == ["mymoney.db"]


def test_csv_files_are_left_alone_and_copied():
    v2_data.write()
    Path("data/cache").mkdir()
    Path("data/cache/price_cache.json").write_text("{}", encoding="utf-8")
    before = v2_data.snapshot()

    result = migration.migrate()

    assert v2_data.snapshot() == before
    backup = Path(result.backup)
    assert backup.parent == Path("data/backups") and backup.name.startswith("pre_v3_")
    for name, body in before.items():
        assert (backup / name).read_bytes() == body
    assert (backup / "cache/price_cache.json").exists()


def test_old_files_without_ids_or_isin_are_upgraded():
    Path("data/assets.csv").write_text(
        "Date,Description,Symbol,Exchange,Platform,Shares,Purchase Price,Currency,Type,Owner\n"
        "2024-01-01,Old,ABC,,,1,2,EUR,S,Alex\n", encoding="utf-8")

    migration.migrate()

    asset = DataStore().load_all()[0]
    assert asset.id and asset.isin == ""


@pytest.mark.parametrize("change, where", [
    ({"assets_csv": v2_data.FILES["assets.csv"].replace("2025-01-02", "2 Jan")},
     "assets.csv line 3"),
    ({"cash_csv": v2_data.FILES["cash.csv"].replace("Covered", "Covered,extra")},
     "cash.csv line 2"),
    ({"cash_csv": v2_data.FILES["cash.csv"].replace("Ireland,Yes", "Ireland,Maybe")},
     "cash.csv line 2"),
    ({"pensions_csv": v2_data.FILES["pensions.csv"].replace("50000.25", "lots")},
     "pensions.csv line"),
    ({"users_csv": v2_data.FILES["users.csv"].replace(",67,", ",soon,")}, "users.csv line 3"),
    ({"assets_csv": v2_data.FILES["assets.csv"].replace("\na2,", "\na1,")}, "same ID"),
    ({"properties_csv": v2_data.FILES["properties.csv"] + "p2,Short row\n"},
     "properties.csv line 3"),
    ({"ai_export_profile_json": "{not json"}, "ai_export_profile.json"),
])
def test_a_row_that_cannot_be_read_stops_everything(change, where):
    v2_data.write(**change)

    with pytest.raises(migration.MigrationError) as error:
        migration.migrate()

    assert where in "\n".join(error.value.problems)
    assert _no_database()


def test_granted_rsu_rows_are_refused_before_anything_changes():
    v2_data.write()
    Path("data/granted-rsus.csv").write_text("ID,Owner\ng1,Alex\n", encoding="utf-8")
    before = v2_data.snapshot()

    with pytest.raises(migration.MigrationError) as error:
        migration.migrate()

    assert "granted-rsus.csv" in error.value.problems[0]
    assert v2_data.snapshot() == before
    assert not Path("data/backups").exists()


@pytest.mark.parametrize("damage", [
    "UPDATE cash_accounts SET balance = '1' WHERE id = 'c1'",
    "DELETE FROM pensions",
    "UPDATE property_owners SET owner = 'Jo' WHERE position = 1",
])
def test_any_difference_stops_everything(monkeypatch, damage):
    v2_data.write()
    real_verify = migration.verify

    def damage_then_verify(records, path):
        with db.connect(path) as conn:
            conn.execute(damage)
        return real_verify(records, path)

    monkeypatch.setattr(migration, "verify", damage_then_verify)

    with pytest.raises(migration.MigrationError):
        migration.migrate()

    assert _no_database()


def test_an_interrupted_run_leaves_no_database_and_the_next_succeeds(monkeypatch):
    v2_data.write()

    def stop(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(migration, "verify", stop)
        with pytest.raises(KeyboardInterrupt):
            migration.migrate()
    assert not db.DB_PATH.exists()
    Path("data/mymoney.db.tmp").write_bytes(b"left by a killed process")

    migration.migrate()

    assert len(DataStore().load_all()) == 2


def test_running_it_twice_is_refused():
    v2_data.write()
    migration.migrate()

    with pytest.raises(migration.AlreadyMigrated):
        migration.migrate()


def test_the_copy_is_private_and_upgrades_keep_file_modes():
    old = Path("data/assets.csv")
    old.write_text(
        "Date,Description,Symbol,Exchange,Platform,Shares,Purchase Price,Currency,Type,Owner\n"
        "2024-01-01,Old,ABC,,,1,2,EUR,S,Alex\n", encoding="utf-8")
    old.chmod(0o600)
    Path("data/cache").mkdir()
    Path("data/cache/price_cache.json").write_text("{}", encoding="utf-8")
    Path("data/backups").mkdir(mode=0o755)

    backup = Path(migration.migrate().backup)

    assert old.stat().st_mode & 0o777 == 0o600
    for path in [backup.parent, backup, *backup.rglob("*")]:
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600), path
