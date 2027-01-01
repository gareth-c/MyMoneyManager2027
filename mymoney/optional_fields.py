"""Optional details on people, pensions, property and cash accounts.

Each field is declared once here and used by the CSV stores, the forms and the
AI export review. A blank value means "not recorded".
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Mapping, Tuple

MAX_LENGTH = 200


@dataclass(frozen=True)
class Field:
    """One optional detail: attribute, CSV column, label and how to read it."""

    attr: str
    column: str
    label: str
    kind: str = "text"  # text, amount, percent or choice
    options: Tuple[str, ...] = ()


USER_FIELDS = (
    Field("residence", "Residence", "Tax residence / domicile"),
    Field("tax_rate", "TaxRate", "Marginal income tax rate (%)", "percent"),
    Field("salary", "Salary", "Gross salary and bonus, yearly", "amount"),
    Field("employer", "Employer", "Employer"),
    Field("risk", "RiskTolerance", "Risk tolerance (1 low, 5 high)", "choice",
          ("1", "2", "3", "4", "5")),
    Field("trading_window", "TradingWindow", "Trading window or pre-clearance applies",
          "choice", ("Yes", "No")),
)

PENSION_FIELDS = (
    Field("pension_type", "Type", "Pension type", "choice",
          ("Occupational", "PRSA", "AVC", "Personal retirement bond", "ARF", "Other")),
    Field("equity_pct", "EquityPct", "Invested in equities (%)", "percent"),
    Field("bond_pct", "BondPct", "Invested in bonds (%)", "percent"),
    Field("cash_pct", "CashPct", "Held in cash (%)", "percent"),
    Field("funds", "Funds", "Fund names"),
    Field("employer_contribution", "EmployerContribution",
          "Part of the yearly contribution paid by the employer", "amount"),
)

PROPERTY_FIELDS = (
    Field("use", "Use", "Use", "choice", ("Home", "Rental", "Holiday", "Other")),
    Field("mortgage", "Mortgage", "Mortgage balance (0 if none; do not also list it "
          "under liabilities)", "amount"),
    Field("mortgage_rate", "MortgageRate", "Mortgage rate (%)", "percent"),
    Field("rental_income", "RentalIncome", "Rental income, yearly", "amount"),
    Field("valuation", "Valuation", "Valuation date and source"),
)

CASH_FIELDS = (
    Field("country", "Country", "Country the account is held in"),
    Field("withholding", "Withholding", "Tax withheld from interest", "choice", ("Yes", "No")),
    Field("guarantee", "Guarantee", "Deposit guarantee cover"),
)


SPECS = {"user": USER_FIELDS, "pension": PENSION_FIELDS,
         "property": PROPERTY_FIELDS, "cash": CASH_FIELDS}


def parse(field: Field, raw: Any) -> Any:
    """Turn one typed or stored value into its Python value; blank gives None or ''."""
    text = "" if raw is None else str(raw).strip()
    if len(text) > MAX_LENGTH:
        raise ValueError(f"{field.label} is too long ({MAX_LENGTH} characters at most)")
    if field.kind in ("amount", "percent"):
        if not text:
            return None
        try:
            value = Decimal(text.replace(",", ""))
        except InvalidOperation:
            raise ValueError(f"{field.label} must be a number") from None
        # Finiteness first: comparing NaN raises InvalidOperation.
        if not value.is_finite() or value < 0 or (field.kind == "percent" and value > 100):
            raise ValueError(f"{field.label} is out of range")
        return value
    if field.kind == "choice" and text and text not in field.options:
        raise ValueError(f"{field.label} must be one of {', '.join(field.options)}")
    return text


def load(fields: Tuple[Field, ...], source: Mapping, key: str = "attr",
         lenient: bool = False) -> Dict[str, Any]:
    """Read fields from a form (key="attr") or CSV row (key="column").

    With lenient set, an unreadable value is treated as blank rather than an error,
    so a hand-edited CSV never loses its record.
    """
    values = {}
    for field in fields:
        try:
            values[field.attr] = parse(field, source.get(getattr(field, key)))
        except ValueError:
            if not lenient:
                raise
            values[field.attr] = parse(field, "")
    return values


def dump(fields: Tuple[Field, ...], record: Any, key: str = "attr") -> Dict[str, str]:
    """Return the fields of a record as text, for a form or a CSV row."""
    values = {}
    for field in fields:
        value = getattr(record, field.attr)
        values[getattr(field, key)] = "" if value is None else str(value)
    return values


def columns(fields: Tuple[Field, ...]) -> list:
    """Return the CSV column names."""
    return [field.column for field in fields]
