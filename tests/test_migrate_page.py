"""With version 2 data present, the app offers the migration and nothing else."""

import importlib
import re
from pathlib import Path

from mymoney import db
from mymoney.auth import generate_hash, save_password_hash
from mymoney.data_store import DataStore
from tests import v2_data
from web import create_app


def _config(text="authentication:\n  enabled: false\n"):
    Path("config/config.yaml").write_text(text, encoding="utf-8")


def _token(page):
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def test_every_page_leads_to_the_migration_until_it_has_run():
    _config()
    v2_data.write()
    client = create_app().test_client()

    for url in ("/", "/settings", "/cash", "/settings/export"):
        assert client.get(url).location == "/migrate"
    page = client.get("/migrate").get_data(as_text=True)
    assert "Migrate to v3" in page
    assert not db.DB_PATH.exists()

    done = client.post("/migrate", data={"csrf_token": _token(page)})

    text = done.get_data(as_text=True)
    assert done.status_code == 200
    assert "Investments" in text and "data/backups/pre_v3_" in text
    assert len(DataStore().load_all()) == 2
    assert client.get("/").status_code == 200
    assert client.get("/migrate").location == "/"


def test_a_new_install_never_sees_it():
    _config()
    client = create_app().test_client()

    assert client.get("/").status_code == 200
    assert client.get("/migrate").location == "/"


def test_a_bad_row_is_explained_and_nothing_is_migrated():
    _config()
    v2_data.write(cash_csv=v2_data.FILES["cash.csv"].replace("2026-12-31", "New Year"))
    client = create_app().test_client()
    token = _token(client.get("/migrate").get_data(as_text=True))

    page = client.post("/migrate", data={"csrf_token": token}).get_data(as_text=True)

    assert "cash.csv line 2" in page
    assert not db.DB_PATH.exists()
    assert client.get("/").location == "/migrate"


def test_the_page_is_behind_sign_in():
    _config("authentication:\n  enabled: true\n")
    save_password_hash(generate_hash("made-up-password"))
    v2_data.write()
    client = create_app().test_client()

    assert "/login" in client.get("/migrate").location
    assert client.get("/login").status_code == 200
    assert client.post("/migrate").status_code in (302, 400)
    assert not db.DB_PATH.exists()


def test_scheduled_jobs_wait_for_the_migration(monkeypatch):
    _config()
    v2_data.write()
    scheduler = importlib.reload(importlib.import_module("app_scheduler"))
    ran = []
    monkeypatch.setattr(scheduler, "run_automated_backup", lambda: ran.append("backup"))
    Path("data/logs").mkdir(exist_ok=True)
    Path("data/logs/scheduler_log.json").write_text('{"x": {}}', encoding="utf-8")

    scheduler._check_and_run_overdue_jobs()  # pylint: disable=protected-access
    scheduler.app.test_client().get("/migrate")

    assert not ran
    assert scheduler._scheduler is None  # pylint: disable=protected-access
