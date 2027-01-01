"""Until version 2 data is migrated, no database may be created beside it."""

from pathlib import Path

import pytest

from mymoney import db
from web import create_app


def test_csv_records_stop_a_database_being_created():
    Path("data/cash.csv").write_text("ID,Owner\n1,Alex\n", encoding="utf-8")

    create_app()
    with pytest.raises(db.MigrationNeeded), db.connect():
        pass

    assert not db.DB_PATH.exists()
    assert Path("data/cash.csv").read_text(encoding="utf-8") == "ID,Owner\n1,Alex\n"


def test_header_only_files_hold_nothing_to_migrate():
    Path("data/cash.csv").write_text("ID,Owner\n", encoding="utf-8")

    create_app()

    assert db.DB_PATH.exists()


def test_an_existing_database_opens_beside_old_files():
    create_app()
    Path("data/cash.csv").write_text("ID,Owner\n1,Alex\n", encoding="utf-8")

    create_app()
