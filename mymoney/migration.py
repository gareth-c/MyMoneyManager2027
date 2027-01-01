"""Move version 2 CSV data into the database, all of it or nothing.

The database is built beside its final place, checked against the files, and only
then renamed into place. The CSV files stay where they are.
"""

import fcntl
import json
import logging
import os
import shutil
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

from mymoney import db, legacy_csv
from mymoney.ai_export_profile import PROFILE_NAME, complete, write_profile
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.pension_store import PensionStore
from mymoney.property_store import PropertyStore
from mymoney.user_store import UserStore

log = logging.getLogger(__name__)

# file name: (what it holds, its store)
KINDS = {
    "assets.csv": ("Investments", DataStore),
    "future-rsus.csv": ("Future RSU grants", FutureRSUStore),
    "cash.csv": ("Cash accounts", CashStore),
    "properties.csv": ("Properties", PropertyStore),
    "pensions.csv": ("Pensions", PensionStore),
    "users.csv": ("Users", UserStore),
}
PROFILE_FILE = "ai_export_profile.json"


class MigrationError(Exception):
    """Nothing was migrated. `problems` says why, one line each."""

    def __init__(self, problems: List[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class AlreadyMigrated(Exception):
    """The database is already there."""


@dataclass
class Result:
    """What was imported."""

    counts: Dict[str, int]
    totals: List[Tuple[str, str, str, Decimal]]
    backup: str


@contextmanager
def _only_one(data_dir: Path) -> Iterator[None]:
    """Let one process migrate at a time."""
    with open(data_dir / "migration.lock", "a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        yield


def refuse_granted_rsus(data_dir: Path) -> None:
    """Stop if grants still wait in the file version 2 moved them out of."""
    if legacy_csv.count_rows(data_dir / "granted-rsus.csv"):
        raise MigrationError([
            "granted-rsus.csv still holds rows. Start a version 2 release that moves them "
            "into assets.csv, check they are there, then try again."
        ])


def _copy_data(data_dir: Path) -> Path:
    """Copy every data file into a new owner-only folder under data/backups."""
    backups = data_dir / "backups"
    backups.mkdir(exist_ok=True)
    backups.chmod(0o700)  # before anything is copied into it
    target = backups / f"pre_v3_{datetime.now():%Y%m%d_%H%M%S_%f}"
    shutil.copytree(data_dir, target,
                    ignore=shutil.ignore_patterns("backups", "mymoney.db*", "migration.lock"))
    for path in (target, *target.rglob("*")):  # copytree copies the source modes
        path.chmod(0o700 if path.is_dir() else 0o600)
    return target


def parse_profile(text: str) -> Dict:
    """Read saved review answers, raising ValueError if they are not a set of answers."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not a set of named answers")
    return complete(data)


def read_files(data_dir: Path) -> Dict:
    """Upgrade and read the CSV files in a folder, refusing to skip any row."""
    legacy_csv.upgrade_columns(data_dir)
    problems: List[str] = []
    records = legacy_csv.read_all(data_dir, problems)
    path = data_dir / PROFILE_FILE
    records[PROFILE_FILE] = None
    if path.exists():
        try:
            records[PROFILE_FILE] = parse_profile(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(f"{PROFILE_FILE}: {exc}")
    if problems:
        raise MigrationError(problems)
    return records


def _import(records: Dict, path: Path) -> None:
    """Write everything into a new database in one transaction."""
    with db.connect(path) as conn, db.transaction(conn):
        for name, (_, store_class) in KINDS.items():
            store = store_class(path)
            for record in records[name]:
                store.import_within(conn, record)
        if records[PROFILE_FILE] is not None:
            write_profile(conn, records[PROFILE_FILE])


def _totals(records: Dict) -> List[Tuple[str, str, str, Decimal]]:
    """Add up money by what it is, whose it is and its currency."""
    sums = defaultdict(Decimal)
    for item in records["assets.csv"]:
        sums["Investments at cost", item.owner, item.currency] += item.shares * item.purchase_price
    for item in records["future-rsus.csv"]:
        sums["Future RSUs at grant price", item.owner, item.currency] += (
            item.shares * item.grant_price)
    for item in records["cash.csv"]:
        sums["Cash", item.owner, item.currency] += item.balance
    for item in records["properties.csv"]:
        sums["Property value", " & ".join(item.owners), item.currency] += item.current_value
    for item in records["pensions.csv"]:
        sums["Pensions", item.owner, item.currency] += item.pot_value
    return sorted((*key, value) for key, value in sums.items())


def verify(records: Dict, path: Path) -> List[Tuple[str, str, str, Decimal]]:
    """Read the new database back and compare it with the files. Return the totals."""
    problems, stored = [], {}
    for name, (label, store_class) in KINDS.items():
        stored[name] = store_class(path).load_all()
        raw = legacy_csv.count_rows(path.parent / name)
        if not raw == len(records[name]) == len(stored[name]):
            problems.append(f"{label}: {raw} rows in {name}, {len(stored[name])} in the database")
        elif stored[name] != records[name]:
            problems.append(f"{label}: a value in the database differs from {name}")
    if records[PROFILE_FILE] is not None:
        with db.connect(path) as conn:
            row = conn.execute("SELECT value FROM settings_json WHERE name = ?",
                               (PROFILE_NAME,)).fetchone()
        if not row or json.loads(row["value"]) != records[PROFILE_FILE]:
            problems.append(f"The saved answers differ from {PROFILE_FILE}")
    totals = _totals(records)
    if not problems and _totals(stored) != totals:
        problems.append("Totals per owner and currency differ")
    if problems:
        raise MigrationError(problems)
    return totals


def _remove(path: Path) -> None:
    """Delete an unfinished database and SQLite's side files."""
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


def _put_in_place(temporary: Path, final: Path) -> None:
    """Fold the write-ahead log into the database file, then rename it."""
    conn = sqlite3.connect(temporary)
    try:
        mode = conn.execute("PRAGMA journal_mode = DELETE").fetchone()[0]
    finally:
        conn.close()
    if mode != "delete" or Path(f"{temporary}-wal").exists():
        raise MigrationError(["The new database could not be closed cleanly. Try again."])
    with open(temporary, "rb") as handle:
        os.fsync(handle.fileno())
    os.replace(temporary, final)
    directory = os.open(final.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def build_checked(records: Dict, path: Path) -> List[Tuple[str, str, str, Decimal]]:
    """Import into a new database beside the files and check it. Return the totals."""
    _import(records, path)
    return verify(records, path)


def migrate() -> Result:
    """Import the CSV files beside the database, and return what was imported."""
    final = db.DB_PATH
    data_dir = final.parent
    temporary = data_dir / f"{final.name}.tmp"
    with _only_one(data_dir):
        if final.exists():
            raise AlreadyMigrated()
        refuse_granted_rsus(data_dir)
        backup = _copy_data(data_dir)  # before the column upgrades rewrite any file
        records = read_files(data_dir)
        _remove(temporary)  # left by a run that was killed
        try:
            totals = build_checked(records, temporary)
            _put_in_place(temporary, final)
        finally:
            _remove(temporary)
        counts = {label: len(records[name]) for name, (label, _) in KINDS.items()}
        log.info("Migrated to the database: %s", counts)
        return Result(counts, totals, str(backup))
