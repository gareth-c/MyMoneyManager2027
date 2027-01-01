"""What a net worth is made of, by asset type, in the base currency."""

from dataclasses import replace
from decimal import Decimal
from typing import Dict

from mymoney.fx_rate_cache import rate_for_request
from mymoney.price_cache import PriceCache


def _add_investment_value(assets, values: dict, base_ccy: str,
                           fx_rate_cache: Dict[str, Decimal]) -> None:
    """Add investment values (stocks and ETFs) to breakdown."""
    for asset in assets:
        latest_price = PriceCache.get_latest_price(asset.symbol)
        if latest_price is None:
            continue
        fx_rate = rate_for_request(asset.currency, base_ccy, fx_rate_cache)
        value = asset.shares * latest_price * fx_rate
        if asset.asset_type == "S":
            values["Stocks"] += value
        elif asset.asset_type == "E":
            values["ETFs"] += value


def _add_cash_value(cash, values: dict, base_ccy: str, fx_rate_cache: Dict[str, Decimal]) -> None:
    """Add cash account values to breakdown."""
    for account in cash:
        fx_rate = rate_for_request(account.currency, base_ccy, fx_rate_cache)
        values["Cash"] += account.balance * fx_rate


def _add_property_value(properties, values: dict, base_ccy: str,
                        fx_rate_cache: Dict[str, Decimal]) -> None:
    """Add property values to breakdown."""
    for prop in properties:
        fx_rate = rate_for_request(prop.currency, base_ccy, fx_rate_cache)
        values["Property"] += (prop.current_value / len(prop.owners)) * fx_rate


def _add_pension_value(pensions, values: dict, base_ccy: str,
                       fx_rate_cache: Dict[str, Decimal]) -> None:
    """Add pension values to breakdown."""
    for pension in pensions:
        fx_rate = rate_for_request(pension.currency, base_ccy, fx_rate_cache)
        values["Pensions"] += pension.pot_value * fx_rate


def _add_granted_rsu_value(granted_rsus, values: dict, base_ccy: str,
                           fx_rate_cache: Dict[str, Decimal]) -> None:
    """Add granted RSU asset values to breakdown."""
    for rsu_asset in granted_rsus:
        latest_price = PriceCache.get_latest_price(rsu_asset.symbol)
        if latest_price is None:
            continue
        fx_rate = rate_for_request(rsu_asset.currency, base_ccy, fx_rate_cache)
        value = rsu_asset.shares * latest_price * fx_rate
        values["Granted RSUs"] += value


def calculate_breakdown(data_sources: dict, base_ccy: str,
                          fx_rate_cache: Dict[str, Decimal] = None) -> dict:
    """Calculate asset breakdown by type.

    Args:
        data_sources: Dict with keys 'assets', 'cash', 'properties', 'pensions', 'granted_rsus'
        base_ccy: Base currency
        fx_rate_cache: Optional FX rate cache dict to reuse across multiple calls
    """
    if fx_rate_cache is None:
        fx_rate_cache = {}
    assets = data_sources["assets"]
    cash = data_sources["cash"]
    properties = data_sources["properties"]
    pensions = data_sources["pensions"]
    granted_rsus = data_sources["granted_rsus"]
    values = {
        "Stocks": Decimal("0"),
        "ETFs": Decimal("0"),
        "Cash": Decimal("0"),
        "Property": Decimal("0"),
        "Pensions": Decimal("0"),
        "Granted RSUs": Decimal("0"),
    }

    _add_investment_value(assets, values, base_ccy, fx_rate_cache)
    _add_cash_value(cash, values, base_ccy, fx_rate_cache)
    _add_property_value(properties, values, base_ccy, fx_rate_cache)
    _add_pension_value(pensions, values, base_ccy, fx_rate_cache)
    _add_granted_rsu_value(granted_rsus, values, base_ccy, fx_rate_cache)

    total = sum(values.values())
    breakdown = {k: {"value": v, "pct": 0, "angle": 0} for k, v in values.items()}
    breakdown["total"] = total

    if total > 0:
        current_angle = 0
        for key in ["Stocks", "ETFs", "Cash", "Property", "Pensions", "Granted RSUs"]:
            pct = float(round((values[key] / total) * 100, 1))
            breakdown[key]["pct"] = pct
            breakdown[key]["angle"] = current_angle
            current_angle += pct * 3.6  # 360 degrees / 100%

    return breakdown


def holdings_breakdown(data_sources: dict, base_ccy: str, household: bool,
                       fx_rate_cache: Dict[str, Decimal] = None) -> dict:
    """The dashboard's split, where a household holds all of a jointly owned property."""
    if household:
        properties = [replace(p, owners=p.owners[:1]) for p in data_sources["properties"]]
        data_sources = {**data_sources, "properties": properties}
    return calculate_breakdown(data_sources, base_ccy, fx_rate_cache)
