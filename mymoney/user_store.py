"""Store for user profiles, which are known by name rather than an ID."""

import sqlite3
from datetime import date
from typing import Dict, Optional

from mymoney import optional_fields
from mymoney.optional_fields import USER_FIELDS
from mymoney.sqlite_store import SqliteStore
from mymoney.user_model import User


class UserStore(SqliteStore[User]):
    """Reads and writes users. Names match ignoring case."""

    TABLE = "users"

    def _from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> User:
        """Build a User from a row."""
        return User(
            name=row["name"].strip(),
            date_of_birth=date.fromisoformat(row["date_of_birth"]),
            retirement_age=row["retirement_age"],
            role=row["role"].strip(),
            **optional_fields.load(USER_FIELDS, dict(row), lenient=True),
        )

    def _to_row(self, record: User) -> Dict:
        """Return a User as column values."""
        details = optional_fields.dump(USER_FIELDS, record)
        return {
            "name": record.name,
            "date_of_birth": record.date_of_birth.isoformat(),
            "retirement_age": record.retirement_age,
            "role": record.role,
            **{name: value or None for name, value in details.items()},
        }

    def get(self, name: str) -> Optional[User]:
        """Return the user with this name, or None."""
        return next((u for u in self.load_all() if u.name.lower() == name.lower()), None)

    def upsert(self, user: User) -> None:
        """Add a user, or replace the one with the same name."""
        self._upsert(user, lambda other: other.name.lower() == user.name.lower())

    def _delete_named(self, conn: sqlite3.Connection, name: str) -> bool:
        """Remove every user with this name."""
        matches = [(number,) for number, user in self._rows(conn)
                   if user.name.lower() == name.lower()]
        conn.executemany("DELETE FROM users WHERE rowid = ?", matches)
        return bool(matches)

    def delete(self, record_id: str) -> bool:  # a user's ID is their name
        """Remove a user by name. Return False if there is none."""
        with self._write() as conn:
            return self._delete_named(conn, record_id)

    def rename(self, old_name: str, user: User) -> None:
        """Replace the user called old_name with one under a new name, in one step."""
        with self._write() as conn:
            self._delete_named(conn, old_name)
            self._delete_named(conn, user.name)
            self._insert(conn, user)
