"""What the SQLite stores share: reading rows and changing one record at a time."""

import logging
import sqlite3
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Dict, Generic, Iterator, List, Optional, TypeVar

from mymoney import db

log = logging.getLogger(__name__)

Record = TypeVar("Record")


class SqliteStore(Generic[Record]):
    """A table of records. Every change is its own transaction and touches one record."""

    TABLE = ""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        """Use the application database unless another path is given."""
        self.db_path = Path(db_path or db.DB_PATH)

    def _to_row(self, record: Record) -> Dict:
        """Return the record as column values."""
        raise NotImplementedError

    def _from_row(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Record:
        """Build a record from a row."""
        raise NotImplementedError

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """Open the database with the write lock held."""
        with db.connect(self.db_path) as conn, db.transaction(conn):
            yield conn

    def _rows(self, conn: sqlite3.Connection, where: str = "", values: tuple = ()) -> List:
        """Return (row number, record) pairs in the order they were added."""
        found = []
        query = f"SELECT rowid AS row_number, * FROM {self.TABLE} {where} ORDER BY rowid"
        for row in conn.execute(query, values).fetchall():
            try:
                found.append((row["row_number"], self._from_row(conn, row)))
            except (ValueError, InvalidOperation) as exc:
                log.warning("Skipping unreadable row %s of %s: %s",
                            row["row_number"], self.TABLE, exc)
        return found

    def _read(self, where: str = "", values: tuple = ()) -> List[Record]:
        """Read records as they were at one moment."""
        with db.connect(self.db_path) as conn:
            conn.execute("BEGIN")
            records = [record for _, record in self._rows(conn, where, values)]
            conn.execute("COMMIT")
        return records

    def load_all(self) -> List[Record]:
        """Return every record."""
        return self._read()

    def get_by_id(self, record_id: str) -> Optional[Record]:
        """Return the record with this ID, or None."""
        return next(iter(self._read("WHERE id = ?", (record_id,))), None)

    def _insert(self, conn: sqlite3.Connection, record: Record) -> None:
        """Add one row."""
        row = self._to_row(record)
        conn.execute(
            f"INSERT INTO {self.TABLE} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            tuple(row.values()),
        )

    def import_within(self, conn: sqlite3.Connection, record: Record) -> None:
        """Add a record for the migration, keeping every decimal exactly as it was read.

        Normal saves round some amounts to two places; a version 2 file may hold more.
        """
        self._insert(conn, record)
        exact = {name: str(value) for name, value in vars(record).items()
                 if isinstance(value, Decimal)}
        if exact and "id" in vars(record):
            columns = ", ".join(f"{name} = ?" for name in exact)
            conn.execute(f"UPDATE {self.TABLE} SET {columns} WHERE id = ?",
                         (*exact.values(), record.id))

    def _replace(self, conn: sqlite3.Connection, row_number: int, record: Record) -> None:
        """Overwrite one row, keeping its place in the order."""
        row = self._to_row(record)
        columns = ", ".join(f"{column} = ?" for column in row)
        conn.execute(f"UPDATE {self.TABLE} SET {columns} WHERE rowid = ?",
                     (*row.values(), row_number))

    def update(self, record: Record) -> bool:
        """Replace the record with the same ID. Return False if there is none."""
        with self._write() as conn:
            found = self._rows(conn, "WHERE id = ?", (record.id,))
            if found:
                self._replace(conn, found[0][0], record)
        return bool(found)

    def delete(self, record_id: str) -> bool:
        """Remove the record with this ID. Return False if there is none."""
        with self._write() as conn:
            return conn.execute(f"DELETE FROM {self.TABLE} WHERE id = ?",
                                (record_id,)).rowcount > 0

    def _upsert(self, record: Record, same: Callable[[Record], bool]) -> None:
        """Replace the first record that `same` accepts, or add this one."""
        with self._write() as conn:
            for row_number, existing in self._rows(conn):
                if same(existing):
                    self._replace(conn, row_number, record)
                    return
            self._insert(conn, record)
