"""The cash page's "Cash today" box: what is held, and a year of interest on top."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from mymoney.cash_model import CashAccount
from mymoney.cash_store import CashStore
from web import create_app


@pytest.fixture
def client():
    Path("config/config.yaml").write_text(
        "authentication:\n  enabled: false\nreporting:\n  dirt_tax_percentage: 33.0\n",
        encoding="utf-8")
    store = CashStore()
    for owner, balance, apr in (("Alex", "40000", "3.00"), ("Sam", "20000", "2.10")):
        store.upsert(CashAccount(owner, f"{owner} Bank", "EUR", Decimal(balance),
                                 Decimal(apr), date(2027, 1, 1)))
    return create_app().test_client()


def _box(client, url):
    page = client.get(url).get_data(as_text=True)
    return " ".join(page.split("Cash today")[1].split("</section>")[0].split())


def test_everyone_sees_cash_today_and_a_year_of_interest(client):
    box = _box(client, "/cash")

    assert "€60,000" in box and "€61,620" in box
    assert "+€1,620" in box and "+2.7%" in box
    assert "€1,085 after DIRT at 33" in box
    assert "width:97.4%" in box and "width:2.6%" in box


def test_the_box_follows_the_chosen_owner(client):
    box = _box(client, "/cash?owner=Sam")

    assert "€20,000" in box and "€20,420" in box


def test_the_cards_the_box_replaces_are_gone(client):
    page = client.get("/cash?owner=Alex").get_data(as_text=True)

    for label in ("Total Value", "Return %", "DIRT Tax Value"):
        assert label not in page
    assert "Highest Return" in page
