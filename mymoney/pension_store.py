"""Store for pensions."""

import sqlite3
from datetime import date
from decimal import Decimal
from typing import Dict

from mymoney import optional_fields
from mymoney.optional_fields import PENSION_FIELDS
from mymoney.pension_model import Pension
from mymoney.sqlite_store import SqliteStore


class PensionStore(SqliteStore[Pension]):
    """Reads and writes pensions."""

    TABLE = "pensions"

    def _from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Pension:
        """Build a Pension from a row."""
        return Pension(
            provider=row["provider"],
            owner=row["owner"],
            pot_value=Decimal(row["pot_value"]),
            currency=row["currency"],
            start_date=date.fromisoformat(row["start_date"]),
            annual_contribution=Decimal(row["annual_contribution"]),
            notes=row["notes"] or "",
            id=row["id"],
            **optional_fields.load(PENSION_FIELDS, dict(row), lenient=True),
        )

    def _to_row(self, record: Pension) -> Dict:
        """Return a Pension as column values."""
        details = optional_fields.dump(PENSION_FIELDS, record)
        return {
            "id": record.id,
            "provider": record.provider,
            "owner": record.owner,
            "pot_value": f"{record.pot_value:.2f}",
            "currency": record.currency,
            "start_date": record.start_date.isoformat(),
            "annual_contribution": f"{record.annual_contribution:.2f}",
            "notes": record.notes or None,
            **{name: value or None for name, value in details.items()},
        }

    def upsert(self, pension: Pension) -> None:
        """Add a pension, or replace the one with the same provider and owner."""
        key = (pension.provider.lower(), pension.owner.lower())
        self._upsert(pension, lambda other: (other.provider.lower(), other.owner.lower()) == key)
