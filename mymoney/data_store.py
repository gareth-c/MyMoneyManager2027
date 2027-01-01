"""Store for investment lots."""

import sqlite3
from datetime import date
from decimal import Decimal
from typing import Dict

from mymoney.models import Asset
from mymoney.sqlite_store import SqliteStore


class DataStore(SqliteStore[Asset]):
    """Reads and writes assets."""

    TABLE = "assets"

    def _from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Asset:
        """Build an Asset from a row."""
        return Asset(
            date=date.fromisoformat(row["date"]),
            description=row["description"],
            symbol=row["symbol"].upper(),
            exchange=row["exchange"],
            platform=row["platform"],
            shares=Decimal(row["shares"]),
            purchase_price=Decimal(row["purchase_price"]),
            currency=row["currency"].upper(),
            asset_type=row["type"].upper(),
            owner=row["owner"].strip(),
            id=row["id"],
            isin=(row["isin"] or "").strip(),
        )

    def _to_row(self, record: Asset) -> Dict:
        """Return an Asset as column values."""
        return {
            "id": record.id,
            "date": record.date.isoformat(),
            "description": record.description,
            "symbol": record.symbol,
            "exchange": record.exchange,
            "platform": record.platform,
            "shares": str(record.shares),
            "purchase_price": str(record.purchase_price),
            "currency": record.currency,
            "type": record.asset_type,
            "owner": record.owner,
            "isin": record.isin or None,
        }

    def add_within(self, conn: sqlite3.Connection, asset: Asset) -> None:
        """Add an asset as part of a transaction the caller holds."""
        self._insert(conn, asset)

    def save_asset(self, asset: Asset) -> None:
        """Add a single asset."""
        with self._write() as conn:
            self.add_within(conn, asset)
