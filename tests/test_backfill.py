"""The net worth backfill that Docker runs before the app."""

import json
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from mymoney.cash_model import CashAccount
from mymoney.cash_store import CashStore
from tests import v2_data

SCRIPT = Path(__file__).parent.parent / "scripts" / "migrate_backfill_networth_timeseries.py"
TIMESERIES = Path("data/cache/networth_over_time.json")


def _run():
    return subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True,
                          check=False)


def test_it_reads_the_database():
    CashStore().upsert(CashAccount("Alex", "Bank", "EUR", Decimal("250"), Decimal("0"),
                                   date(2026, 1, 1)))

    assert _run().returncode == 0

    history = json.loads(TIMESERIES.read_text(encoding="utf-8"))
    assert len(history) == 60
    assert set(map(json.dumps, history.values())) == {json.dumps({"Alex": 250.0, "All": 250.0})}


def test_it_waits_for_the_migration_without_failing():
    v2_data.write()

    result = _run()

    assert result.returncode == 0, result.stderr
    assert not TIMESERIES.exists() and not Path("data/mymoney.db").exists()
