"""Changes that happen together are all kept."""

import multiprocessing
from datetime import date
from decimal import Decimal

from mymoney.cash_model import CashAccount
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.models import Asset, FutureRSU
from mymoney.user_model import User
from mymoney.user_store import UserStore


def _grant():
    return FutureRSU(date(2026, 1, 1), "", "ABC", "", "", Decimal("1"), Decimal("2"),
                     date(2027, 1, 1), "USD", "Alex")


def _asset():
    return Asset(date(2027, 1, 1), "", "ABC", "", "", Decimal("1"), Decimal("2"), "USD",
                 "R", "Alex")


def test_vesting_twice_adds_one_holding():
    grant = _grant()
    FutureRSUStore().save_rsu(grant)

    assert FutureRSUStore().vest(grant.id, _asset())
    assert not FutureRSUStore().vest(grant.id, _asset())

    assert len(DataStore().load_all()) == 1
    assert not FutureRSUStore().load_all()


def test_changing_a_deleted_record_does_not_bring_it_back():
    asset = _asset()
    DataStore().save_asset(asset)
    assert DataStore().delete(asset.id)

    assert not DataStore().update(asset)
    assert not DataStore().load_all()


def test_renaming_a_user_replaces_them():
    UserStore().upsert(User("Alex", date(1980, 1, 1), 66, "Parent"))
    renamed = User("Sam", date(1980, 1, 1), 66, "Parent")

    UserStore().rename("alex", renamed)

    assert UserStore().load_all() == [renamed]


def _save_accounts(owner):
    """Run in another process: save accounts one at a time, as requests would."""
    for number in range(15):
        CashStore().upsert(CashAccount(owner, f"Bank {number}", "EUR", Decimal("1"),
                                       Decimal("0"), date(2026, 1, 1)))


def test_processes_saving_at_once_keep_every_change():
    context = multiprocessing.get_context("spawn")
    workers = [context.Process(target=_save_accounts, args=(name,)) for name in ("a", "b", "c")]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=60)

    assert [worker.exitcode for worker in workers] == [0, 0, 0]
    assert len(CashStore().load_all()) == 45
