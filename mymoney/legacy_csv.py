"""Read version 2 CSV files, strictly, for the move to the database.

Version 2 skipped a row it could not read. Here that would lose the record, so
every unreadable row is reported instead.
"""

import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Callable, Dict, List, Tuple
from uuid import uuid4

from mymoney import optional_fields
from mymoney.atomic_file import write_atomic
from mymoney.cash_model import CashAccount
from mymoney.models import Asset, FutureRSU
from mymoney.optional_fields import CASH_FIELDS, PENSION_FIELDS, PROPERTY_FIELDS, USER_FIELDS
from mymoney.pension_model import Pension
from mymoney.property_model import Property
from mymoney.user_model import User

# Files whose rows have IDs
_ID_FILES = ("assets.csv", "cash.csv", "properties.csv", "pensions.csv", "future-rsus.csv")


def _asset(row: Dict[str, str]) -> Asset:
    return Asset(
        date=date.fromisoformat(row["Date"]), description=row["Description"],
        symbol=row["Symbol"].upper(), exchange=row["Exchange"], platform=row["Platform"],
        shares=Decimal(row["Shares"]), purchase_price=Decimal(row["Purchase Price"]),
        currency=row["Currency"].upper(), asset_type=row["Type"].upper(),
        owner=row["Owner"].strip(), id=row["ID"], isin=row.get("ISIN", "").strip(),
    )


def _future_rsu(row: Dict[str, str]) -> FutureRSU:
    return FutureRSU(
        grant_date=date.fromisoformat(row["Date"]), description=row["Description"],
        symbol=row["Symbol"].upper(), exchange=row["Exchange"], platform=row["Platform"],
        shares=Decimal(row["Shares"]), grant_price=Decimal(row["Grant Price"]),
        vesting_date=date.fromisoformat(row["Vesting Date"]),
        currency=row["Currency"].upper(), owner=row["Owner"].strip(), id=row["ID"],
    )


def _cash(row: Dict[str, str]) -> CashAccount:
    maturity = row.get("Maturity Date", "").strip()
    return CashAccount(
        owner=row["Owner"].strip(), institution=row["Institution"].strip(),
        currency=row["Currency"].strip().upper(), balance=Decimal(row["Balance"].strip()),
        apr=Decimal(row["APR"].strip()),
        date_updated=date.fromisoformat(row["Date Updated"].strip()),
        account_type=row.get("Account Type", "Demand").strip() or "Demand",
        maturity_date=date.fromisoformat(maturity) if maturity else None, id=row["ID"],
        **optional_fields.load(CASH_FIELDS, row, "column"),
    )


def _property(row: Dict[str, str]) -> Property:
    return Property(
        property_name=row["PropertyName"].strip(),
        purchase_date=date.fromisoformat(row["PurchaseDate"].strip()),
        purchase_price=Decimal(row["PurchasePrice"].strip()),
        current_value=Decimal(row["CurrentValue"].strip()),
        currency=row["Currency"].strip().upper(),
        owners=[o.strip() for o in row["Owners"].split(";") if o.strip()], id=row["ID"],
        **optional_fields.load(PROPERTY_FIELDS, row, "column"),
    )


def _pension(row: Dict[str, str]) -> Pension:
    return Pension(
        provider=row["Provider"], owner=row["Owner"], pot_value=Decimal(row["PotValue"]),
        currency=row["Currency"], start_date=date.fromisoformat(row["StartDate"]),
        annual_contribution=Decimal(row["AnnualContribution"]), notes=row["Notes"],
        id=row["ID"], **optional_fields.load(PENSION_FIELDS, row, "column"),
    )


def _user(row: Dict[str, str]) -> User:
    return User(
        name=row["Name"].strip(), date_of_birth=date.fromisoformat(row["DateOfBirth"]),
        retirement_age=int(row["RetirementAge"]), role=row["Role"].strip(),
        **optional_fields.load(USER_FIELDS, row, "column"),
    )


# file name, parser, and the newline mode version 2 opened it with
_PARSERS: Dict[str, Tuple[Callable, object]] = {
    "assets.csv": (_asset, ""),
    "future-rsus.csv": (_future_rsu, ""),
    "cash.csv": (_cash, ""),
    "properties.csv": (_property, None),
    "pensions.csv": (_pension, None),
    "users.csv": (_user, None),
}


def count_rows(path: Path) -> int:
    """Count the rows under the header, whether or not they can be read."""
    if not path.exists():
        return 0
    with open(path, "r", newline="", encoding="utf-8") as handle:
        return max(0, sum(1 for row in csv.reader(handle) if row) - 1)


def _read_file(path: Path, parse: Callable, newline, problems: List[str]) -> list:
    """Parse one file, noting every row that cannot be read."""
    records, seen = [], set()
    with open(path, "r", newline=newline, encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            where = f"{path.name} line {reader.line_num}"
            if any(value.strip() for value in row.get(None, [])):
                problems.append(f"{where}: more values than there are columns")
                continue
            try:
                record = parse(row)
            except Exception as exc:  # pylint: disable=broad-except
                problems.append(f"{where}: {type(exc).__name__}: {exc}")
                continue
            if path.name in _ID_FILES:
                if not record.id or record.id in seen:
                    problems.append(f"{where}: no ID, or the same ID as an earlier row")
                seen.add(record.id)
            records.append(record)
    return records


def read_all(data_dir: Path, problems: List[str]) -> Dict[str, list]:
    """Return the records of each file by file name, adding what is wrong to problems."""
    found = {}
    for name, (parse, newline) in _PARSERS.items():
        path = data_dir / name
        found[name] = []
        if path.exists():
            try:
                found[name] = _read_file(path, parse, newline, problems)
            except (UnicodeDecodeError, csv.Error) as exc:
                problems.append(f"{name}: {exc}")
    return found


def _rewrite(path: Path, change: Callable) -> None:
    """Apply change(header, rows) to a file if it returns new content."""
    with open(path, "r", newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        return
    changed = change(rows[0], rows[1:])
    if changed is None:
        return
    text = io.StringIO()
    csv.writer(text).writerows(changed)
    write_atomic(path, text.getvalue().encode("utf-8"))


def _add_ids(header: list, rows: list):
    if header and header[0] == "ID":
        return None
    return [["ID"] + header] + [[str(uuid4())] + row for row in rows if row]


def _add_isin(header: list, rows: list):
    if "ISIN" in header:
        return None
    return [header + ["ISIN"]] + [row + [""] for row in rows if row]


def upgrade_columns(data_dir: Path) -> None:
    """Add the ID and ISIN columns that version 2 added to older files at start-up."""
    for name in _ID_FILES:
        if (data_dir / name).exists():
            _rewrite(data_dir / name, _add_ids)
    if (data_dir / "assets.csv").exists():
        _rewrite(data_dir / "assets.csv", _add_isin)
