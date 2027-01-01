"""Section 8 of the AI export review: pensions and age-related relief headroom."""

from decimal import Decimal
from typing import Dict, List, Optional

from mymoney.ai_export_profile import scrub, scrub_label

MISSING = "not recorded"
EARNINGS_CAP = Decimal("115000")
# (age below, percentage of earnings that qualifies for relief)
_AGE_LIMITS = ((30, 15), (40, 20), (50, 25), (55, 30), (60, 35), (200, 40))


def age_limit(age: int) -> int:
    """Return the Irish age-related percentage limit for pension relief."""
    return next(pct for below, pct in _AGE_LIMITS if age < below)


def headroom(member: Dict, pots: List) -> Optional[Decimal]:
    """Estimate this year's unused relief, or None if anything needed is missing.

    Needs the person's salary and, for each of their pensions, the employer's
    share of the yearly contribution. Assumes all figures are in euro.
    """
    salary = member["user"].salary
    if salary is None or any(p.employer_contribution is None or p.currency != "EUR"
                             for p in pots):
        return None
    own = sum((p.annual_contribution - p.employer_contribution for p in pots), Decimal("0"))
    limit = min(salary, EARNINGS_CAP) * Decimal(age_limit(member["age"])) / Decimal("100")
    return max(limit - max(own, Decimal("0")), Decimal("0"))


def _money(value: Optional[Decimal], symbol: str) -> str:
    """Format an amount, or say it is not recorded."""
    return MISSING if value is None else f"{symbol}{value:,.0f}"


def _percent(value: Optional[Decimal]) -> str:
    """Format a percentage, or say it is not recorded."""
    return MISSING if value is None else f"{value:g}%"


def pensions_section(data: Dict) -> List[str]:
    """Return section 8 as Markdown lines."""
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get(data["base"], data["base"] + " ")
    headings = ["Scheme", "Type", "Owner", f"Value {symbol}", "Equity %", "Bond %", "Cash %",
                "Fund(s)", "Employee contribution/yr", "Employer contribution/yr"]
    lines = ["## 8. Pensions"]
    rows = []
    for row in data["pensions"]:
        pot = row["item"]
        employer = pot.employer_contribution
        total = data["fx"].convert(pot.annual_contribution, pot.currency)
        paid = None if employer is None else data["fx"].convert(employer, pot.currency)
        own = None if paid is None or total is None else max(total - paid, Decimal("0"))
        own_text = _money(own, symbol)
        if own is None:
            own_text = f"{_money(total, symbol)} total, split not recorded"
        rows.append([
            scrub_label(pot.provider), pot.pension_type or MISSING, pot.owner,
            _money(row["value"], symbol), _percent(pot.equity_pct), _percent(pot.bond_pct),
            _percent(pot.cash_pct), scrub(pot.funds) or MISSING, own_text,
            _money(paid, symbol),
        ])
    if not rows:
        return lines + ["None recorded."]
    lines += ["| " + " | ".join(headings) + " |", "|" + "---|" * len(headings)]
    lines += ["| " + " | ".join(str(v).replace("|", "/") for v in r) + " |" for r in rows]
    for member in data["members"]:
        if member["user"].role == "Child":
            continue
        pots = [r["item"] for r in data["pensions"] if r["item"].owner == member["name"]]
        left = headroom(member, pots) if data["base"] == "EUR" else None
        lines += ["", f"Age-limit headroom, {member['name']} (estimate, "
                  f"{age_limit(member['age'])}% of salary up to {symbol}{EARNINGS_CAP:,.0f}, "
                  f"less own contributions): "
                  + (_money(left, symbol) if left is not None else
                     "not worked out, needs salary and each pension's employer share")]
    return lines
