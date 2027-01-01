"""Owners who have records but are not users can be listed and their records deleted."""

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from mymoney.cash_model import CashAccount
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.models import Asset
from mymoney.user_model import User
from mymoney.user_store import UserStore
from web import create_app


def _asset(owner):
    return Asset(date(2026, 1, 1), "", "ABC", "", "", Decimal("1"), Decimal("2"), "EUR", "S",
                 owner)


def test_orphaned_owner_is_listed_and_their_records_deleted():
    Path("config/config.yaml").write_text("authentication:\n  enabled: false\n",
                                          encoding="utf-8")
    client = create_app().test_client()
    UserStore().upsert(User("Alex", date(1980, 1, 1), 66, "Parent"))
    for owner in ("Alex", "Ghost"):
        DataStore().save_asset(_asset(owner))
        CashStore().upsert(CashAccount(owner, "Bank", "EUR", Decimal("1"), Decimal("0"),
                                       date(2026, 1, 1)))

    page = client.get("/settings").get_data(as_text=True)
    assert "/settings/owners/Ghost/delete" in page
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    client.post("/settings/owners/Ghost/delete", data={"csrf_token": token})

    assert [a.owner for a in DataStore().load_all()] == ["Alex"]
    assert [c.owner for c in CashStore().load_all()] == ["Alex"]
