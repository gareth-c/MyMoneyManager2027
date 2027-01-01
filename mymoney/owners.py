"""Owners named on records. Properties are shared and are not counted here."""

from typing import Set

from mymoney import db

_OWNED_TABLES = ("assets", "cash_accounts", "pensions", "future_rsus")


def owners_with_records() -> Set[str]:
    """Return every owner named on an investment, account, pension or grant."""
    query = " UNION ".join(f"SELECT trim(owner) FROM {table}" for table in _OWNED_TABLES)
    with db.connect() as conn:
        return {row[0] for row in conn.execute(query) if row[0]}


def delete_owner_records(name: str) -> None:
    """Delete an owner's records from all of those tables, or from none."""
    with db.connect() as conn, db.transaction(conn):
        for table in _OWNED_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE trim(owner) = ?", (name,))
