"""Store for unvested RSU grants."""

import sqlite3
from datetime import date
from decimal import Decimal
from typing import Dict

from mymoney.data_store import DataStore
from mymoney.models import Asset, FutureRSU
from mymoney.sqlite_store import SqliteStore


class FutureRSUStore(SqliteStore[FutureRSU]):
    """Reads and writes future RSU grants."""

    TABLE = "future_rsus"

    def _from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> FutureRSU:
        """Build a FutureRSU from a row."""
        return FutureRSU(
            grant_date=date.fromisoformat(row["grant_date"]),
            description=row["description"],
            symbol=row["symbol"].upper(),
            exchange=row["exchange"],
            platform=row["platform"],
            shares=Decimal(row["shares"]),
            grant_price=Decimal(row["grant_price"]),
            vesting_date=date.fromisoformat(row["vesting_date"]),
            currency=row["currency"].upper(),
            owner=row["owner"].strip(),
            id=row["id"],
        )

    def _to_row(self, record: FutureRSU) -> Dict:
        """Return a FutureRSU as column values."""
        return {
            "id": record.id,
            "grant_date": record.grant_date.isoformat(),
            "description": record.description,
            "symbol": record.symbol,
            "exchange": record.exchange,
            "platform": record.platform,
            "shares": str(record.shares),
            "grant_price": str(record.grant_price),
            "vesting_date": record.vesting_date.isoformat(),
            "currency": record.currency,
            "owner": record.owner,
        }

    def save_rsu(self, rsu: FutureRSU) -> None:
        """Add a single grant."""
        with self._write() as conn:
            self._insert(conn, rsu)

    def vest(self, rsu_id: str, asset: Asset) -> bool:
        """Swap a grant for its vested asset in one step.

        Return False, adding nothing, if the grant has already gone.
        """
        with self._write() as conn:
            if not conn.execute("DELETE FROM future_rsus WHERE id = ?", (rsu_id,)).rowcount:
                return False
            DataStore(self.db_path).add_within(conn, asset)
        return True
