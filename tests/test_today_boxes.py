"""The summary boxes on the pensions, properties and future RSU pages."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from mymoney.pension_model import Pension
from mymoney.pension_store import PensionStore
from web import create_app


@pytest.fixture
def client():
    Path("config/config.yaml").write_text("authentication:\n  enabled: false\n",
                                          encoding="utf-8")
    return create_app().test_client()


def _box(client, url, title):
    page = client.get(url).get_data(as_text=True)
    return " ".join(page.split(title)[1].split("</section>")[0].split())


def test_pensions_today_and_a_year_ahead(client):
    for owner, pot, paid in (("Alex", "110000", "8000"), ("Sam", "70000", "4000")):
        PensionStore().upsert(Pension(f"{owner} Pensions", owner, Decimal(pot), "EUR",
                                      annual_contribution=Decimal(paid)))

    box = _box(client, "/pensions", "Pensions today")
    sam = _box(client, "/pensions?owner=Sam", "Pensions today")

    assert "€180,000" in box and "€201,600" in box
    assert "€12,000 paid in, €9,600 growth" in box and "+€21,600" in box
    assert "€70,000" in sam and "€77,700" in sam
