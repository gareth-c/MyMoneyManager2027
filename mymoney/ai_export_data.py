"""Gathers and values the household's holdings for the AI export review."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional

from mymoney.ai_export_profile import load_profile, parse_liabilities, scrub_label
from mymoney.app_config import (
    get_all_users, get_base_currency, get_capital_gains_tax_percentage,
    get_deemed_disposal_tax_percentage, get_dirt_tax_percentage,
    get_income_tax_percentage,
)
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.pension_store import PensionStore
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate
from mymoney.property_store import PropertyStore

PENSION_WRAPPERS = ("Pension", "PRSA", "AVC")
_EU_ISIN = ("AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR",
            "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "MT", "NL", "NO", "PL", "PT",
            "RO", "SE", "SI", "SK")
_US_EXCHANGES = ("NASDAQ", "NYSE")


class Converter:  # pylint: disable=too-few-public-methods
    """Converts to the base currency, remembering the rates used and any that failed."""

    def __init__(self, base: str):
        """Start with no rates fetched."""
        self.base = base
        self.rates: Dict[str, Optional[Decimal]] = {}

    def convert(self, amount: Decimal, currency: str) -> Optional[Decimal]:
        """Return amount in the base currency, or None if there is no rate."""
        if currency == self.base:
            return amount
        if currency not in self.rates:
            rate = fetch_fx_rate(currency, self.base)
            self.rates[currency] = Decimal(str(rate)) if rate else None
        rate = self.rates[currency]
        return amount * rate if rate else None


def add_years(day: date, years: int) -> date:
    """Return the same day a number of years later (29 February becomes 28)."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def next_deemed_disposal(bought: date, today: date) -> date:
    """Return the next eighth anniversary of a purchase, on or after today."""
    years = 8
    while add_years(bought, years) < today:
        years += 8
    return add_years(bought, years)


def _tax_regime(asset, wrapper: str, rates: Dict) -> tuple:
    """Return (regime label, whether exit tax and deemed disposal apply)."""
    if wrapper in PENSION_WRAPPERS:
        return "Gross roll-up (pension)", False
    cgt = f"CGT {rates['cgt']:g}%"
    if asset.asset_type != "E":
        return cgt, False
    exit_tax = f"Exit tax {rates['exit']:g}%"
    if asset.isin:
        if asset.isin[:2].upper() in _EU_ISIN:
            return exit_tax, True
        return f"{cgt} (non-EU ETF, confirm)", False
    if asset.exchange.upper() in _US_EXCHANGES:
        return f"{cgt} (US-listed ETF, confirm)", False
    return f"{exit_tax} assumed (no ISIN, confirm)", True


def _lot(asset, fx: Converter, today: date) -> Dict:
    """Return one purchase lot with price, value, cost and gain."""
    price = PriceCache.get_latest_price(asset.symbol)
    value = fx.convert(asset.shares * price, asset.currency) if price else None
    cost = fx.convert(asset.shares * asset.purchase_price, asset.currency)
    gain = value - cost if value is not None and cost is not None else None
    return {
        "asset": asset, "price": price, "value": value, "cost": cost, "gain": gain,
        "due": None, "due_tax": Decimal("0"), "today": today,
    }


def _classify(lot: Dict, wrappers: Dict[str, str], rates: Dict) -> None:
    """Add wrapper, tax regime and deemed disposal date to a stock or ETF lot."""
    asset = lot["asset"]
    wrapper = wrappers.get(f"{asset.owner}|{asset.platform}", "Taxable")
    regime, exit_applies = _tax_regime(asset, wrapper, rates)
    lot["wrapper"], lot["regime"] = wrapper, regime
    if exit_applies:
        lot["due"] = next_deemed_disposal(asset.date, lot["today"])
        gain = max(lot["gain"] or Decimal("0"), Decimal("0"))
        lot["due_tax"] = gain * Decimal(str(rates["exit"])) / Decimal("100")


def _valued(items: list, attr: str, fx: Converter) -> List[Dict]:
    """Return rows of (item, value in base currency) for cash, pensions or property."""
    return [{"item": i, "value": fx.convert(getattr(i, attr), i.currency)} for i in items]


def _unvested(fx: Converter, today: date, income_tax: float) -> List[Dict]:
    """Return unvested grants with estimated gross and after-tax value."""
    rows = []
    for rsu in sorted(FutureRSUStore().load_all(), key=lambda r: r.vesting_date):
        price = PriceCache.get_latest_price(rsu.symbol)
        gross = fx.convert(rsu.shares * price, rsu.currency) if price else None
        net = None
        if gross is not None:
            net = gross * (Decimal("1") - Decimal(str(income_tax)) / Decimal("100"))
        rows.append({"rsu": rsu, "gross": gross, "net": net, "overdue": rsu.vesting_date < today})
    return rows


def _members(today: date) -> List[Dict]:
    """Return household members with age and retirement age."""
    members = []
    for user in get_all_users():
        born = user.date_of_birth
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        members.append({"name": user.name, "age": age, "retire": user.retirement_age,
                        "user": user})
    return members


def _mortgages(properties: List[Dict], fx: Converter) -> List[Dict]:
    """Return a liability row for each property with a mortgage balance."""
    rows = []
    for row in properties:
        home = row["item"]
        balance = fx.convert(home.mortgage, home.currency) if home.mortgage else None
        if balance:
            rate = f"{home.mortgage_rate:g}%" if home.mortgage_rate is not None else ""
            rows.append({"name": f"Mortgage: {home.property_name}", "balance": balance,
                         "rate": rate, "monthly": "", "end": ""})
    return rows


def total(rows: List[Dict]) -> Decimal:
    """Sum the values of rows, ignoring any that could not be valued."""
    return sum((r["value"] for r in rows if r["value"] is not None), Decimal("0"))


def _gaps(data: Dict) -> List[str]:
    """Return plain sentences naming anything left out of the totals."""
    gaps = []
    unpriced = sorted({lot["asset"].symbol for lot in data["lots"] + data["vested"]
                       if lot["value"] is None})
    if unpriced:
        gaps.append(f"No price or rate, so left out of totals: {', '.join(unpriced)}.")
    failed = sorted(c for c, rate in data["fx"].rates.items() if rate is None)
    if failed:
        gaps.append(f"No exchange rate for {', '.join(failed)}; those amounts are left out.")
    return gaps


def collect(today: Optional[date] = None) -> Dict:
    """Load every store and value it in the base currency."""
    today = today or date.today()
    fx = Converter(get_base_currency())
    profile = load_profile()
    rates = {
        "cgt": get_capital_gains_tax_percentage(),
        "exit": get_deemed_disposal_tax_percentage(),
        "income": get_income_tax_percentage(),
        "dirt": get_dirt_tax_percentage(),
    }
    assets = sorted(DataStore().load_all(), key=lambda a: (a.owner, a.platform, a.symbol, a.date))
    lots = [_lot(a, fx, today) for a in assets if a.asset_type in ("S", "E")]
    for lot in lots:
        _classify(lot, profile["wrappers"], rates)
    data = {
        "today": today, "base": fx.base, "fx": fx, "profile": profile, "rates": rates,
        "lots": lots,
        "vested": [_lot(a, fx, today) for a in assets if a.asset_type == "R"],
        "unvested": _unvested(fx, today, rates["income"]),
        "cash": _valued(CashStore().load_all(), "balance", fx),
        "pensions": _valued(PensionStore().load_all(), "pot_value", fx),
        "properties": _valued(PropertyStore().load_all(), "current_value", fx),
        "liabilities": parse_liabilities(profile["liabilities"]),
        "members": _members(today),
    }
    data["liabilities"] += _mortgages(data["properties"], fx)
    data["totals"] = _totals(data)
    data["gaps"] = _gaps(data)
    return data


def _totals(data: Dict) -> Dict[str, Decimal]:
    """Return each asset class total, liabilities, net worth and liquid net worth."""
    by_type = defaultdict(list)
    for lot in data["lots"]:
        by_type[lot["asset"].asset_type].append(lot)
    totals = {
        "Stocks": total(by_type["S"]),
        "ETFs": total(by_type["E"]),
        "Cash and deposits": total(data["cash"]),
        "Vested RSUs": total(data["vested"]),
        "Pensions": total(data["pensions"]),
        "Property": total(data["properties"]),
    }
    owed = sum((row["balance"] for row in data["liabilities"]), Decimal("0"))
    net = sum(totals.values(), Decimal("0")) - owed
    totals["Liabilities"] = owed
    totals["net"] = net
    totals["liquid"] = net - totals["Property"] - totals["Pensions"] + owed
    return totals


def household_wrappers() -> List[Dict]:
    """Return each owner and platform holding stocks or ETFs, with its wrapper."""
    saved = load_profile()["wrappers"]
    pairs = sorted({(a.owner, a.platform) for a in DataStore().load_all()
                    if a.asset_type in ("S", "E")})
    return [{"owner": owner, "platform": platform, "shown": scrub_label(platform),
             "key": f"{owner}|{platform}",
             "wrapper": saved.get(f"{owner}|{platform}", "Taxable")}
            for owner, platform in pairs]
