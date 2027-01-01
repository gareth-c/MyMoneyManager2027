"""Write the database's records as CSV files, in the layout version 2 read."""

import csv
import io
import json
from decimal import Decimal
from pathlib import Path
from typing import Callable, Dict, Tuple

from mymoney import db, optional_fields
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.optional_fields import CASH_FIELDS, PENSION_FIELDS, PROPERTY_FIELDS, USER_FIELDS
from mymoney.pension_store import PensionStore
from mymoney.property_store import PropertyStore
from mymoney.user_store import UserStore

_PROFILE_FILE = "ai_export_profile.json"

# file name: (store, columns as (header, attribute), optional fields)
_LAYOUT: Dict[str, Tuple[Callable, str, tuple]] = {
    "assets.csv": (DataStore, (
        "ID=id Date=date Description=description Symbol=symbol Exchange=exchange "
        "Platform=platform Shares=shares Purchase_Price=purchase_price Currency=currency "
        "Type=asset_type Owner=owner ISIN=isin"), ()),
    "future-rsus.csv": (FutureRSUStore, (
        "ID=id Date=grant_date Description=description Symbol=symbol Exchange=exchange "
        "Platform=platform Shares=shares Grant_Price=grant_price Vesting_Date=vesting_date "
        "Currency=currency Owner=owner"), ()),
    "cash.csv": (CashStore, (
        "ID=id Owner=owner Institution=institution Currency=currency Balance=balance APR=apr "
        "Date_Updated=date_updated Account_Type=account_type Maturity_Date=maturity_date"),
        CASH_FIELDS),
    "properties.csv": (PropertyStore, (
        "ID=id PropertyName=property_name PurchaseDate=purchase_date "
        "PurchasePrice=purchase_price CurrentValue=current_value Currency=currency "
        "Owners=owners"), PROPERTY_FIELDS),
    "pensions.csv": (PensionStore, (
        "ID=id Provider=provider Owner=owner PotValue=pot_value Currency=currency "
        "StartDate=start_date AnnualContribution=annual_contribution Notes=notes"),
        PENSION_FIELDS),
    "users.csv": (UserStore, (
        "Name=name DateOfBirth=date_of_birth RetirementAge=retirement_age Role=role"),
        USER_FIELDS),
}


def _text(value) -> str:
    """Return a value as version 2 wrote it."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, list):
        return ";".join(value)
    return str(value)  # a date prints as YYYY-MM-DD


def _csv_file(records: list, layout: str, extra: tuple) -> bytes:
    """Return one file's contents, header included even when there are no records."""
    # An underscore in a header stands for a space
    columns = [tuple(item.split("=")) for item in layout.split()]
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow([header.replace("_", " ") for header, _ in columns]
                    + optional_fields.columns(extra))
    for record in records:
        details = optional_fields.dump(extra, record, "column")
        writer.writerow([_text(getattr(record, attr)) for _, attr in columns]
                        + list(details.values()))
    return text.getvalue().encode("utf-8")


def export_files(database: Path) -> Dict[str, bytes]:
    """Return the CSV files, and the saved review answers, by file name."""
    files = {name: _csv_file(store(database).load_all(), layout, extra)
             for name, (store, layout, extra) in _LAYOUT.items()}
    with db.connect(database) as conn:
        row = conn.execute("SELECT value FROM settings_json WHERE name = 'ai_export_profile'"
                           ).fetchone()
    if row:
        files[_PROFILE_FILE] = json.dumps(json.loads(row["value"]), indent=2).encode("utf-8")
    return files
