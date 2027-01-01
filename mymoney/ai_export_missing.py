"""Lists the optional details still to be filled in, for the dashboard and AI export review."""

from typing import Dict, List, Optional

from mymoney.ai_export_profile import load_profile, scrub_label
from mymoney.app_config import get_all_users
from mymoney.cash_store import CashStore
from mymoney.optional_fields import (
    CASH_FIELDS, PENSION_FIELDS, PROPERTY_FIELDS, USER_FIELDS,
)
from mymoney.pension_store import PensionStore
from mymoney.property_store import PropertyStore

_SHORT = {
    "residence": "tax residence", "tax_rate": "tax rate", "salary": "salary",
    "employer": "employer", "risk": "risk tolerance", "trading_window": "trading window",
    "pension_type": "type", "funds": "fund names",
    "employer_contribution": "employer contribution", "use": "use",
    "mortgage": "mortgage (0 if none)", "mortgage_rate": "mortgage rate",
    "rental_income": "rental income", "valuation": "valuation date and source",
    "country": "country", "withholding": "withholding tax", "guarantee": "guarantee cover",
}
_ALLOCATION = ("equity_pct", "bond_pct", "cash_pct")
_HOUSEHOLD = (("spend", "yearly spend"), ("goals", "goals"),
              ("emergency_fund", "emergency fund"))


def _blank(record, attr: str) -> bool:
    """Return whether an optional value has not been filled in."""
    return getattr(record, attr) in ("", None)


def _wanted(record, fields) -> List[str]:
    """Return the labels of blank fields that apply to this record."""
    names = []
    for field in fields:
        attr = field.attr
        if attr == "rental_income" and record.use != "Rental":
            continue
        if attr == "mortgage_rate" and not record.mortgage:
            continue
        if attr not in _ALLOCATION and _blank(record, attr):
            names.append(_SHORT[attr])
    if fields is PENSION_FIELDS and all(_blank(record, a) for a in _ALLOCATION):
        names.append("equity, bond and cash split")
    return names


def missing_details(data: Dict) -> List[Dict]:
    """Return one entry per person, record or the household with something blank."""
    found = []

    def add(kind: str, key: str, who: str, items: List[str], owners=()) -> None:
        if items:
            found.append({"kind": kind, "key": key, "who": who, "items": items,
                          "owners": list(owners)})

    for member in data["members"]:
        user = member["user"]
        fields = USER_FIELDS if user.role != "Child" else USER_FIELDS[:1]
        add("person", user.name, user.name, _wanted(user, fields), [user.name])
    for row in data["pensions"]:
        pot = row["item"]
        name = scrub_label(pot.provider)
        if "pension" not in name.lower():
            name += " pension"
        add("pension", pot.id, f"{name} ({pot.owner})",
            _wanted(pot, PENSION_FIELDS), [pot.owner])
    for row in data["properties"]:
        home = row["item"]
        add("property", home.id, scrub_label(home.property_name), _wanted(home, PROPERTY_FIELDS),
            home.owners)
    for row in data["cash"]:
        account = row["item"]
        add("cash", account.id, f"{scrub_label(account.institution)} ({account.owner})",
            _wanted(account, CASH_FIELDS), [account.owner])
    saved = data["profile"]["fields"]
    add("household", "", "Household",
        [label for key, label in _HOUSEHOLD if not saved.get(key)])
    return found


def current_missing(owner: Optional[str] = None) -> List[Dict]:
    """Return what is blank now, without valuing anything, optionally for one person.

    Household entries belong to everyone, so they are kept for any owner.
    """
    found = missing_details({
        "members": [{"user": user} for user in get_all_users()],
        "pensions": [{"item": item} for item in PensionStore().load_all()],
        "properties": [{"item": item} for item in PropertyStore().load_all()],
        "cash": [{"item": item} for item in CashStore().load_all()],
        "profile": load_profile(),
    })
    if not owner:
        return found
    return [e for e in found if e["kind"] == "household" or owner in e["owners"]]
