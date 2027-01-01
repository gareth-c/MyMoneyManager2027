"""Flask Blueprint for the Portfolio Analyser report."""

from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Optional

from flask import Blueprint, render_template, request

from mymoney.app_config import get_base_currency, get_owner_order
from mymoney.data_store import DataStore
from mymoney.justetf_fetcher import get_etf_allocations
from mymoney.metadata_fetcher import get_asset_metadata
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate

portfolio_analyser_bp = Blueprint("portfolio_analyser", __name__)

_STOCK_TYPES = {"S", "E", "R"}


def _get_price(symbol: str) -> Optional[Decimal]:
    """Return latest cached price for symbol."""
    return PriceCache.get_latest_price(symbol)


def _asset_value(asset, base_ccy: str) -> Decimal:
    """Compute asset value in base currency."""
    price = _get_price(asset.symbol)
    if price is None:
        return Decimal("0")
    fx = Decimal(str(fetch_fx_rate(asset.currency, base_ccy) or 1))
    return Decimal(str(asset.shares)) * price * fx


def _load_filtered_assets(owner: str) -> list:
    """Load all investment-type assets, optionally filtered by owner."""
    all_assets = DataStore().load_all()
    if owner == "Everyone":
        return [a for a in all_assets if a.asset_type in _STOCK_TYPES]
    return [a for a in all_assets if a.asset_type in _STOCK_TYPES and a.owner == owner]


def _enrich(asset, base_ccy: str) -> dict:
    """Return a dict merging asset fields with metadata and computed value."""
    meta = get_asset_metadata(asset.symbol, asset.exchange)
    value = _asset_value(asset, base_ccy)
    return {
        "symbol": asset.symbol,
        "isin": asset.isin,
        "description": asset.description,
        "owner": asset.owner,
        "shares": asset.shares,
        "asset_type": asset.asset_type,
        "exchange": asset.exchange,
        "platform": asset.platform,
        "currency": asset.currency,
        "sector": meta["sector"] if asset.asset_type != "E" else "ETF / Fund",
        "country": meta["country"] if asset.asset_type != "E" else "ETF / Fund",
        "value": value,
        "justetf": None,
    }


def _pct(value: Decimal, total: Decimal) -> float:
    """Return value as percentage of total, or 0 if total is zero."""
    if total == 0:
        return 0.0
    return float(value / total * 100)


def _etf_expanded_rows(etf_row: dict, alloc_key: str, alloc_list: list) -> List[dict]:
    """Expand an ETF row into weighted contribution rows for a breakdown dimension.

    Each allocation bucket (country or sector) from JustETF becomes a separate
    row whose value is the ETF's total value × the allocation percentage.
    """
    result = []
    for alloc in alloc_list:
        weight = Decimal(str(alloc["pct"])) / Decimal("100")
        result.append({
            **etf_row,
            alloc_key: alloc["name"],
            "value": etf_row["value"] * weight,
            "description": f"{etf_row['symbol']} ({alloc['pct']:.1f}%)",
            "is_etf_contribution": True,
        })
    return result


def _build_breakdown(rows: List[dict], key: str, total: Decimal) -> List[dict]:
    """Aggregate rows by a string key into sorted breakdown list."""
    empty: dict = {"value": Decimal("0"), "count": 0, "holdings": []}
    groups: Dict[str, dict] = defaultdict(lambda: dict(empty))
    for row in rows:
        label = row[key]
        groups[label]["value"] += row["value"]
        groups[label]["count"] += 1
        groups[label]["holdings"].append(row)
    result = []
    for label, g in groups.items():
        result.append({
            "label": label,
            "value": g["value"],
            "count": g["count"],
            "pct": _pct(g["value"], total),
            "holdings": sorted(g["holdings"], key=lambda h: h["value"], reverse=True),
        })
    return sorted(result, key=lambda r: r["value"], reverse=True)


def _build_overlap(base_ccy: str) -> List[dict]:
    """Find symbols held by 2+ owners and return overlap data."""
    all_assets = DataStore().load_all()
    by_symbol: Dict[str, List[dict]] = defaultdict(list)
    for a in all_assets:
        if a.asset_type not in _STOCK_TYPES:
            continue
        by_symbol[a.symbol].append({
            "owner": a.owner,
            "description": a.description,
            "shares": a.shares,
            "value": _asset_value(a, base_ccy),
        })

    result = []
    for symbol, entries in by_symbol.items():
        owners_seen = {e["owner"] for e in entries}
        if len(owners_seen) < 2:
            continue
        by_owner: Dict[str, dict] = {}
        description = entries[0]["description"]
        for e in entries:
            by_owner.setdefault(e["owner"], {"shares": Decimal("0"), "value": Decimal("0")})
            by_owner[e["owner"]]["shares"] += Decimal(str(e["shares"]))
            by_owner[e["owner"]]["value"] += e["value"]
        result.append({
            "symbol": symbol,
            "description": description,
            "owners": [
                {"name": o, "shares": d["shares"], "value": d["value"]}
                for o, d in sorted(by_owner.items())
            ],
            "total_value": sum(d["value"] for d in by_owner.values()),
        })
    return sorted(result, key=lambda r: r["total_value"], reverse=True)


def _attach_justetf(etf_rows: List[dict]) -> None:
    """Fetch JustETF allocation data for each ETF row that has an ISIN (in-place)."""
    for row in etf_rows:
        if row.get("isin"):
            row["justetf"] = get_etf_allocations(row["isin"])


def _build_sector_country_rows(
    stocks: List[dict], etfs: List[dict], total: Decimal
) -> tuple:
    """Build sector and country breakdown rows, expanding ETFs via JustETF data."""
    sector_inputs = list(stocks)
    country_inputs = list(stocks)

    for etf in etfs:
        alloc = etf.get("justetf")
        if alloc:
            sector_inputs.extend(_etf_expanded_rows(etf, "sector", alloc["sectors"]))
            country_inputs.extend(_etf_expanded_rows(etf, "country", alloc["countries"]))
        else:
            sector_inputs.append({**etf, "sector": "ETF / Fund"})
            country_inputs.append({**etf, "country": "ETF / Fund"})

    return (
        _build_breakdown(sector_inputs, "sector", total),
        _build_breakdown(country_inputs, "country", total),
    )


@portfolio_analyser_bp.route("/reports/portfolio-analyser")
def portfolio_analyser():
    """Portfolio Analyser: sector, country, platform, and overlap breakdown."""
    owner_order = get_owner_order()
    base_ccy = get_base_currency()
    selected_owner = request.args.get("owner") or "Everyone"

    assets = _load_filtered_assets(selected_owner)
    enriched = [_enrich(a, base_ccy) for a in assets]

    total_value = sum(r["value"] for r in enriched)
    stocks = [r for r in enriched if r["asset_type"] != "E"]
    etfs = [r for r in enriched if r["asset_type"] == "E"]
    etfs = sorted(etfs, key=lambda r: r["value"], reverse=True)

    _attach_justetf(etfs)

    sector_rows, country_rows = _build_sector_country_rows(stocks, etfs, total_value)
    platform_rows = _build_breakdown(enriched, "platform", total_value)

    overlap_rows = _build_overlap(base_ccy) if selected_owner == "Everyone" else []

    excluded_labels = {"Unknown", "ETF / Fund"}
    unique_countries = {r["label"] for r in country_rows if r["label"] not in excluded_labels}
    unique_sectors = {r["label"] for r in sector_rows if r["label"] not in excluded_labels}

    return render_template(
        "portfolio_analyser.html",
        selected_owner=selected_owner,
        owner_order=owner_order,
        base_currency=base_ccy,
        total_value=total_value,
        holdings_count=len(enriched),
        country_count=len(unique_countries),
        sector_count=len(unique_sectors),
        sector_rows=sector_rows,
        country_rows=country_rows,
        platform_rows=platform_rows,
        etf_rows=etfs,
        overlap_rows=overlap_rows,
    )
