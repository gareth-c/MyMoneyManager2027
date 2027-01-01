"""Store for cash and savings accounts."""

import sqlite3
from datetime import date
from decimal import Decimal
from typing import Dict, Tuple

from mymoney import optional_fields
from mymoney.cash_model import CashAccount
from mymoney.optional_fields import CASH_FIELDS
from mymoney.sqlite_store import SqliteStore


class CashStore(SqliteStore[CashAccount]):
    """Reads and writes cash accounts."""

    TABLE = "cash_accounts"

    def _from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> CashAccount:
        """Build a CashAccount from a row."""
        maturity = row["maturity_date"]
        return CashAccount(
            owner=row["owner"].strip(),
            institution=row["institution"].strip(),
            currency=row["currency"].strip().upper(),
            balance=Decimal(row["balance"]),
            apr=Decimal(row["apr"]),
            date_updated=date.fromisoformat(row["date_updated"]),
            account_type=row["account_type"],
            maturity_date=date.fromisoformat(maturity) if maturity else None,
            id=row["id"],
            **optional_fields.load(CASH_FIELDS, dict(row), lenient=True),
        )

    def _to_row(self, record: CashAccount) -> Dict:
        """Return a CashAccount as column values."""
        details = optional_fields.dump(CASH_FIELDS, record)
        return {
            "id": record.id,
            "owner": record.owner,
            "institution": record.institution,
            "currency": record.currency,
            "balance": f"{record.balance:.2f}",
            "apr": f"{record.apr:.2f}",
            "date_updated": record.date_updated.isoformat(),
            "account_type": record.account_type,
            "maturity_date": record.maturity_date.isoformat() if record.maturity_date else None,
            **{name: value or None for name, value in details.items()},
        }

    def upsert(self, account: CashAccount) -> None:
        """Add an account, or replace the one with the same owner, institution and currency."""
        key = _account_key(account)
        self._upsert(account, lambda existing: _account_key(existing) == key)


def _account_key(acc: CashAccount) -> Tuple[str, str, str]:
    """Return a normalised (owner, institution, currency) tuple for deduplication."""
    return (acc.owner.lower(), acc.institution.lower(), acc.currency.upper())
