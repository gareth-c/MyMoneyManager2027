"""The summary boxes on the pensions, properties and future RSU pages."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from mymoney.pension_model import Pension
from mymoney.pension_store import PensionStore
from mymoney.property_model import Property
from mymoney.property_store import PropertyStore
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


def _property(name, paid, value, owners, **extra):
    PropertyStore().upsert(Property(name, date(2020, 1, 1), Decimal(paid), Decimal(value),
                                    "EUR", owners, **extra))


def test_property_today_against_the_price_paid(client):
    _property("Family home", "400000", "520000", ["Alex", "Sam"], mortgage=Decimal("210000"))

    box = _box(client, "/properties", "Property today")
    sam = _box(client, "/properties?owner=Sam", "Property today")

    assert "€520,000" in box and "€400,000" in box
    assert "+€120,000" in box and "+30.0%" in box and "€310,000 after mortgages" in box
    assert "€260,000" in sam and "€155,000 after mortgages" in sam


def test_a_property_worth_less_than_paid_shows_the_loss(client):
    _property("Flat", "200000", "150000", ["Alex"])

    box = _box(client, "/properties", "Property today")

    assert "−€50,000" in box and "−25.0%" in box and 'class="down" style="width:75.0%"' in box
    assert "after mortgages" not in box
