"""Save, reload, upsert and delete for each of the six stores.

Dataclass equality compares
every field, and every field here holds a non-default value where it can.
"""

from dataclasses import fields, replace
from datetime import date
from decimal import Decimal

import pytest

from mymoney.cash_model import CashAccount
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.models import Asset, FutureRSU
from mymoney.pension_model import Pension
from mymoney.pension_store import PensionStore
from mymoney.property_model import Property
from mymoney.property_store import PropertyStore
from mymoney.user_model import User
from mymoney.user_store import UserStore

TEXT = 'Comma, "quote" and accent é'

# name: (store class, record, a change to it, another record)
CASES = {
    "assets": (
        DataStore,
        Asset(date(2024, 2, 29), TEXT, "ABC", "XETRA", "Broker", Decimal("1.23456789"),
              Decimal("10.005"), "EUR", "E", "Alex", isin="IE0000000001"),
        {"shares": Decimal("2.5")},
        Asset(date(2025, 1, 2), "Other", "XYZ", "NYSE", "Broker", Decimal("3"),
              Decimal("0"), "USD", "R", "Sam"),
    ),
    "future_rsus": (
        FutureRSUStore,
        FutureRSU(date(2024, 3, 1), TEXT, "ABC", "NASDAQ", "Plan", Decimal("12.5"),
                  Decimal("101.125"), date(2028, 3, 1), "USD", "Alex"),
        {"vesting_date": date(2029, 3, 1)},
        FutureRSU(date(2025, 3, 1), "Other", "XYZ", "NYSE", "Plan", Decimal("1"),
                  Decimal("5"), date(2027, 3, 1), "GBP", "Sam"),
    ),
    "cash": (
        CashStore,
        CashAccount("Alex", TEXT, "EUR", Decimal("1000.50"), Decimal("2.25"),
                    date(2026, 12, 31), "Deposit", date(2027, 6, 30),
                    country="Ireland", withholding="Yes", guarantee="Covered"),
        {"balance": Decimal("2000.75")},
        CashAccount("Sam", "Other Bank", "GBP", Decimal("0.00"), Decimal("0.00"),
                    date(2026, 1, 1)),
    ),
    "properties": (
        PropertyStore,
        Property(TEXT, date(2020, 5, 17), Decimal("250000.00"), Decimal("310000.55"), "EUR",
                 ["Alex", "Sam"], use="Rental", mortgage=Decimal("100000.00"),
                 mortgage_rate=Decimal("3.15"), rental_income=Decimal("12000"),
                 valuation="Agent, 2026"),
        {"current_value": Decimal("320000.00")},
        Property("Cabin", date(2022, 1, 1), Decimal("1.00"), Decimal("2.00"), "GBP", ["Jo"]),
    ),
    "pensions": (
        PensionStore,
        Pension(TEXT, "Alex", Decimal("50000.25"), "EUR", date(2015, 9, 1),
                Decimal("6000.00"), "Line one\nLine two", pension_type="PRSA",
                equity_pct=Decimal("70"), bond_pct=Decimal("20"), cash_pct=Decimal("10"),
                funds="World index", employer_contribution=Decimal("2000")),
        {"pot_value": Decimal("51000.00")},
        Pension("Other", "Sam", Decimal("1.00"), "GBP", date(2020, 1, 1)),
    ),
    "users": (
        UserStore,
        User("Alex", date(1980, 4, 5), 66, "Parent", residence="Ireland",
             tax_rate=Decimal("40"), salary=Decimal("60000"), employer=TEXT, risk="3",
             trading_window="Yes"),
        {"retirement_age": 68},
        User("Sam", date(2012, 7, 8), 67, "Child"),
    ),
}


def _add(store, record):
    """Add a record the way the application does for this store."""
    if isinstance(store, DataStore):
        store.save_asset(record)
    elif isinstance(store, FutureRSUStore):
        store.save_rsu(record)
    else:
        store.upsert(record)


def _update(store, record):
    """Replace a record the way the application does for this store."""
    if hasattr(store, "upsert"):
        store.upsert(record)
    elif hasattr(store, "update"):
        assert store.update(record)
    else:
        store.save_all([record if item.id == record.id else item for item in store.load_all()])


def _delete(store, record):
    """Remove one record the way the application does for this store."""
    if isinstance(store, UserStore):
        store.delete(record.name)
    elif hasattr(store, "delete"):
        assert store.delete(record.id)
    else:
        store.save_all([item for item in store.load_all() if item.id != record.id])


def _by_id(records):
    return sorted(records, key=lambda item: getattr(item, "id", None) or item.name)


@pytest.fixture(params=CASES)
def case(request):
    store_class, record, change, other = CASES[request.param]
    return store_class, record, change, other


def test_new_store_is_empty(case):
    assert case[0]().load_all() == []


def test_save_and_reload_keeps_every_field(case):
    store_class, record, _, other = case
    _add(store_class(), record)
    _add(store_class(), other)

    loaded = _by_id(store_class().load_all())

    assert loaded == _by_id([record, other])
    for item, original in zip(loaded, _by_id([record, other])):
        for field in fields(original):
            value = getattr(original, field.name)
            assert isinstance(getattr(item, field.name), type(value)), field.name


def test_update_replaces_only_that_record(case):
    store_class, record, change, other = case
    _add(store_class(), record)
    _add(store_class(), other)
    changed = replace(record, **change)

    _update(store_class(), changed)

    assert _by_id(store_class().load_all()) == _by_id([changed, other])


def test_delete_removes_only_that_record(case):
    store_class, record, _, other = case
    _add(store_class(), record)
    _add(store_class(), other)

    _delete(store_class(), record)

    assert store_class().load_all() == [other]


@pytest.mark.parametrize("name", ["assets", "future_rsus", "cash", "properties",
                                  "pensions"])
def test_get_by_id(name):
    store_class, record, _, other = CASES[name]
    _add(store_class(), record)
    _add(store_class(), other)

    assert store_class().get_by_id(record.id) == record
    assert store_class().get_by_id("missing") is None


@pytest.mark.parametrize("name, change", [
    ("cash", {"owner": "ALEX"}),
    ("properties", {"property_name": TEXT.upper()}),
    ("pensions", {"provider": TEXT.upper()}),
    ("users", {"name": "ALEX"}),
])
def test_upsert_matches_on_name_ignoring_case(name, change):
    """These stores treat the same name as the same record, whatever its ID."""
    store_class, record, _, _ = CASES[name]
    store_class().upsert(record)
    again = replace(record, **change)
    if hasattr(again, "id"):
        again = replace(again, id="a-different-id")

    store_class().upsert(again)

    assert store_class().load_all() == [again]


def test_user_get_ignores_case():
    _, record, _, _ = CASES["users"]
    UserStore().upsert(record)

    assert UserStore().get("aLeX") == record
    assert UserStore().get("nobody") is None
