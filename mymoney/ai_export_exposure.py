"""Look-through exposure (liquid assets and pensions) for the AI export review."""

from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Tuple

from mymoney.justetf_fetcher import get_etf_allocations
from mymoney.metadata_fetcher import get_asset_metadata

_EUROPE = {"Ireland", "United Kingdom", "France", "Germany", "Netherlands", "Switzerland",
           "Spain", "Italy", "Sweden", "Denmark", "Norway", "Finland", "Belgium", "Austria",
           "Portugal", "Luxembourg"}
_EMERGING = {"China", "India", "Brazil", "Taiwan", "South Korea", "South Africa", "Mexico",
             "Indonesia", "Thailand", "Malaysia", "Saudi Arabia", "Poland", "Turkey"}
REGIONS = ("US", "Europe", "EM", "Japan", "Other", "Not known")


def _region(country: str) -> str:
    """Map a country name to one of the export's regions."""
    if country in ("United States", "USA", "US"):
        return "US"
    if country == "Japan":
        return "Japan"
    if country in _EUROPE:
        return "Europe"
    if country in _EMERGING:
        return "EM"
    if country in ("Unknown", "ETF / Fund", "Other", ""):
        return "Not known"
    return "Other"


def _lot_regions(lot: Dict) -> List[Tuple[str, Decimal]]:
    """Return (region, value) parts for one lot, looking through ETFs where possible."""
    asset, value = lot["asset"], lot["value"]
    if asset.asset_type != "E":
        return [(_region(get_asset_metadata(asset.symbol, asset.exchange)["country"]), value)]
    allocation = get_etf_allocations(asset.isin) if asset.isin else None
    if not allocation or not allocation["countries"]:
        return [("Not known", value)]
    return [(_region(c["name"]), value * Decimal(str(c["pct"])) / Decimal("100"))
            for c in allocation["countries"]]


def _shares(parts: Dict[str, Decimal], whole: Decimal) -> Dict[str, float]:
    """Turn amounts into percentages of a whole."""
    if not whole:
        return {key: 0.0 for key in parts}
    return {key: float(value / whole * 100) for key, value in parts.items()}


def _regions(lots: List[Dict], pensions: Decimal) -> Dict[str, float]:
    """Return the regional split of investments and pensions."""
    parts = {region: Decimal("0") for region in REGIONS}
    for lot in lots:
        for region, value in _lot_regions(lot):
            parts[region] += value
    parts["Not known"] += pensions
    return _shares(parts, sum(parts.values(), Decimal("0")))


def _currencies(data: Dict, lots: List[Dict]) -> Dict[str, float]:
    """Return the split by the currency each holding is priced or held in."""
    parts: Dict[str, Decimal] = defaultdict(Decimal)
    for lot in lots:
        parts[lot["asset"].currency] += lot["value"]
    for row in data["cash"] + data["pensions"]:
        if row["value"] is not None:
            parts[row["item"].currency] += row["value"]
    return _shares(parts, sum(parts.values(), Decimal("0")))


def _concentrated(data: Dict, lots: List[Dict], held: Dict[str, Decimal],
                  base: Decimal) -> List[Tuple[str, float, float]]:
    """Return single stocks over 5%, with and without unvested grants."""
    stocks = {lot["asset"].symbol for lot in lots if lot["asset"].asset_type != "E"}
    unvested: Dict[str, Decimal] = defaultdict(Decimal)
    for row in data["unvested"]:
        if row["gross"] is not None:
            unvested[row["rsu"].symbol] += row["gross"]
            stocks.add(row["rsu"].symbol)
    found = []
    for symbol in sorted(stocks):
        now = held.get(symbol, Decimal("0"))
        extra = unvested.get(symbol, Decimal("0"))
        share = float(now / base * 100) if base else 0.0
        with_unvested = float((now + extra) / (base + extra) * 100) if base + extra else 0.0
        if max(share, with_unvested) > 5:
            found.append((symbol, share, with_unvested))
    return found


def exposure(data: Dict) -> Dict:
    """Return region, currency, concentration and largest holdings."""
    lots = [lot for lot in data["lots"] + data["vested"] if lot["value"] is not None]
    totals = data["totals"]
    base = totals["liquid"] + totals["Pensions"]
    held: Dict[str, Decimal] = defaultdict(Decimal)
    for lot in lots:
        held[lot["asset"].symbol] += lot["value"]
    largest = sorted(held.items(), key=lambda pair: pair[1], reverse=True)[:10]
    return {
        "regions": _regions(lots, totals["Pensions"]),
        "currencies": _currencies(data, lots),
        "concentrated": _concentrated(data, lots, held, base),
        "largest": [(symbol, float(value / base * 100) if base else 0.0)
                    for symbol, value in largest],
    }
