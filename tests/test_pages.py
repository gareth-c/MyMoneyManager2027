"""Every page renders with one record of each kind in the database."""

from pathlib import Path

import pytest
import requests

from tests.test_stores import CASES
from web import create_app

PAGES = [
    "/", "/settings", "/investments/stocks", "/investments/etfs", "/cash", "/properties",
    "/pensions", "/future-rsus",
]


@pytest.fixture
def client(monkeypatch):
    Path("config/config.yaml").write_text("authentication:\n  enabled: false\n",
                                          encoding="utf-8")
    monkeypatch.setattr("requests.get", _offline)
    app = create_app()
    for name in ("assets", "future_rsus", "cash", "properties", "pensions", "users"):
        store_class, record = CASES[name][0], CASES[name][1]
        store = store_class()
        add = getattr(store, "save_asset", None) or getattr(store, "save_rsu", None)
        (add or store.upsert)(record)
    return app.test_client()


def _offline(*args, **kwargs):
    raise requests.ConnectionError("no network in tests")


def _urls(app):
    """Every GET page, with real IDs filled in."""
    ids = {"asset_id": CASES["assets"][1].id, "account_id": CASES["cash"][1].id,
           "property_id": CASES["properties"][1].id, "pension_id": CASES["pensions"][1].id,
           "rsu_id": CASES["future_rsus"][1].id}
    skip = ("static", "auth.", "settings.download_backup", "settings.export_data")
    with app.test_request_context():
        from flask import url_for  # pylint: disable=import-outside-toplevel
        for rule in app.url_map.iter_rules():
            if "GET" not in rule.methods or rule.endpoint.startswith(skip):
                continue
            if set(rule.arguments) <= set(ids):
                yield url_for(rule.endpoint, **{name: ids[name] for name in rule.arguments})


def test_every_page_renders(client):
    urls = sorted(_urls(client.application))
    assert len(urls) > 20

    failed = [(url, status) for url in urls
              if (status := client.get(url).status_code) not in (200, 302)]

    assert not failed


def test_editing_through_the_pages_changes_the_database(client):
    account = CASES["cash"][1]
    page = client.get("/cash/add").get_data(as_text=True)
    token = page.split('name="csrf_token" value="')[1].split('"')[0]

    response = client.post(f"/cash/delete/{account.id}", data={"csrf_token": token})

    assert response.status_code == 302
    assert CASES["cash"][0]().get_by_id(account.id) is None
