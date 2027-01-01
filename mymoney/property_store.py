"""Store for properties, with one row per owner in property_owners."""

import sqlite3
from datetime import date
from decimal import Decimal
from typing import Dict

from mymoney import optional_fields
from mymoney.optional_fields import PROPERTY_FIELDS
from mymoney.property_model import Property
from mymoney.sqlite_store import SqliteStore


class PropertyStore(SqliteStore[Property]):
    """Reads and writes properties."""

    TABLE = "properties"

    def _from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Property:
        """Build a Property from a row and its owner rows."""
        owners = conn.execute(
            "SELECT owner FROM property_owners WHERE property_id = ? ORDER BY position",
            (row["id"],),
        )
        return Property(
            property_name=row["property_name"].strip(),
            purchase_date=date.fromisoformat(row["purchase_date"]),
            purchase_price=Decimal(row["purchase_price"]),
            current_value=Decimal(row["current_value"]),
            currency=row["currency"].strip().upper(),
            owners=[owner["owner"] for owner in owners.fetchall()],
            id=row["id"],
            **optional_fields.load(PROPERTY_FIELDS, dict(row), lenient=True),
        )

    def _to_row(self, record: Property) -> Dict:
        """Return a Property, without its owners, as column values."""
        details = optional_fields.dump(PROPERTY_FIELDS, record)
        return {
            "id": record.id,
            "property_name": record.property_name,
            "purchase_date": record.purchase_date.isoformat(),
            "purchase_price": f"{record.purchase_price:.2f}",
            "current_value": f"{record.current_value:.2f}",
            "currency": record.currency,
            **{name: value or None for name, value in details.items()},
        }

    @staticmethod
    def _add_owners(conn: sqlite3.Connection, record: Property) -> None:
        """Write a property's owners in order."""
        conn.executemany(
            "INSERT INTO property_owners (property_id, position, owner) VALUES (?, ?, ?)",
            [(record.id, position, owner) for position, owner in enumerate(record.owners)],
        )

    def _insert(self, conn: sqlite3.Connection, record: Property) -> None:
        """Add a property and its owners."""
        super()._insert(conn, record)
        self._add_owners(conn, record)

    def _replace(self, conn: sqlite3.Connection, row_number: int, record: Property) -> None:
        """Overwrite a property and its owners."""
        # Owners go first: the ID they point to may be about to change.
        conn.execute("DELETE FROM property_owners WHERE property_id ="
                     " (SELECT id FROM properties WHERE rowid = ?)", (row_number,))
        super()._replace(conn, row_number, record)
        self._add_owners(conn, record)

    def upsert(self, prop: Property) -> None:
        """Add a property, or replace the one with the same name."""
        key = prop.property_name.strip().lower()
        self._upsert(prop, lambda existing: existing.property_name.strip().lower() == key)
