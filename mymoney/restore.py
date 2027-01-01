"""Replace records from an imported backup or CSV files.

Everything is read and checked in a temporary folder first. The database is then
changed in one transaction.
"""

import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Dict

from mymoney import db, migration
from mymoney.ai_export_profile import PROFILE_NAME, complete, write_profile

DATABASE_FILE = "mymoney.db"


def _from_backup(path: Path) -> Dict:
    """Read every record from a backup's database, refusing to lose any."""
    try:
        with closing(sqlite3.connect(path)) as conn:
            if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
                raise migration.MigrationError(["The database in the ZIP is not a backup."])
        records, problems = {}, []
        for name, (label, store_class) in migration.KINDS.items():
            records[name] = store_class(path).load_all()
            with db.connect(path) as conn:
                rows = conn.execute(f"SELECT count(*) FROM {store_class.TABLE}").fetchone()[0]
            if rows != len(records[name]):
                problems.append(f"{label}: some rows in the database cannot be read")
        with db.connect(path) as conn:
            row = conn.execute("SELECT value FROM settings_json WHERE name = ?",
                               (PROFILE_NAME,)).fetchone()
        records[migration.PROFILE_FILE] = migration.parse_profile(row["value"]) if row else None
    except (sqlite3.Error, db.SchemaError, ValueError) as exc:
        raise migration.MigrationError([f"The database in the ZIP is damaged: {exc}"]) from exc
    if problems:
        raise migration.MigrationError(problems)
    return records


def _replace(records: Dict, names: list) -> None:
    """Swap the named kinds of record for the new ones, all or none."""
    with db.connect() as conn, db.transaction(conn):
        for name in names:
            if name == migration.PROFILE_FILE:
                conn.execute("DELETE FROM settings_json WHERE name = ?", (PROFILE_NAME,))
                if records[name] is not None:
                    write_profile(conn, complete(records[name]))
                continue
            store = migration.KINDS[name][1]()
            conn.execute(f"DELETE FROM {store.TABLE}")
            for record in records[name]:
                store.import_within(conn, record)


def restore(files: Dict[str, bytes]) -> None:
    """Import data files given by name: a backup's database, or CSV files.

    A database replaces every record. CSV files replace only what they hold.
    Raises migration.MigrationError, having changed nothing, if they cannot be read.
    """
    if DATABASE_FILE in files and len(files) > 1:
        raise migration.MigrationError(["The ZIP holds both a database and CSV files."])
    db.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=db.DB_PATH.parent, prefix=".import-") as folder:
        staging = Path(folder)
        for name, body in files.items():
            (staging / name).write_bytes(body)
        if DATABASE_FILE in files:
            records = _from_backup(staging / DATABASE_FILE)
            names = [*migration.KINDS, migration.PROFILE_FILE]
        else:
            migration.refuse_granted_rsus(staging)
            records = migration.read_files(staging)
            migration.build_checked(records, staging / "staged.db")  # not the guarded name
            names = [name for name in (*migration.KINDS, migration.PROFILE_FILE) if name in files]
        _replace(records, names)
