"""Dashboard route for MyMoneyManager."""
# pylint: disable=duplicate-code

import json
import logging
import math
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, render_template, request

from mymoney.ai_export_missing import current_missing
from mymoney.app_config import (
    get_base_currency,
    get_owner_order,
    get_owner_retirement_dates,
)
from mymoney.breakdown import holdings_breakdown
from mymoney.cash_store import CashStore
from mymoney.dashboard_metrics import (
    calculate_confidence_score,
    calculate_retirement_readiness,
)
from mymoney.data_store import DataStore
from mymoney.fx_rate_cache import rate_for_request
from mymoney.pension_store import PensionStore
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate
from mymoney.property_store import PropertyStore

LOG = logging.getLogger(__name__)

main_bp = Blueprint("main", __name__)

NET_WORTH_CACHE_PATH = Path("data/cache/net_worth.json")




def _load_net_worth_cache() -> Tuple[Optional[Dict[str, Dict[str, str]]], Optional[str]]:
    """Load cached net worth from JSON file.

    Returns:
        (net_worth_data, timestamp) or (None, None) if cache doesn't exist
    """
    if not NET_WORTH_CACHE_PATH.exists():
        return None, None
    try:
        with open(NET_WORTH_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            # Try new format with 'current' key first, fall back to old format
            if "current" in data:
                current = data.get("current", {})
                return current.get("data"), current.get("timestamp")
            return data.get("data"), data.get("timestamp")
    except (json.JSONDecodeError, KeyError):
        return None, None


def _get_owner_total(data_dict: Dict, owner: Optional[str] = None) -> Decimal:
    """Get total net worth for specific owner or all owners.

    Args:
        data_dict: Net worth data dictionary
        owner: Owner name or None for all owners

    Returns:
        Decimal total net worth
    """
    if owner and owner in data_dict:
        return Decimal(str(data_dict[owner].get("total", 0)))

    # Sum all owners
    total = Decimal("0")
    for owner_data in data_dict.values():
        total += Decimal(str(owner_data.get("total", 0)))
    return total


def _get_7d_net_worth_change(owner: Optional[str] = None) -> Tuple[Decimal, bool]:
    """Calculate net worth change over last 7 days.

    Args:
        owner: Optional owner name for per-owner calculation

    Returns:
        (change_amount, is_positive) where change_amount is absolute Decimal
        and is_positive is True for gains, False for losses
    """
    if not NET_WORTH_CACHE_PATH.exists():
        return Decimal("0"), True

    try:
        with open(NET_WORTH_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        current = data.get("current", {})
        current_ts = current.get("timestamp")
        if not current_ts:
            return Decimal("0"), True

        current_total = _get_owner_total(current.get("data", {}), owner)
        snapshots = data.get("snapshots", [])
        if not snapshots:
            return Decimal("0"), True

        target_time = datetime.fromisoformat(current_ts).timestamp() - (7 * 24 * 3600)
        best_snapshot = None

        for snapshot in reversed(snapshots):
            snap_ts = snapshot.get("timestamp")
            if not snap_ts:
                continue
            try:
                if datetime.fromisoformat(snap_ts).timestamp() <= target_time:
                    best_snapshot = snapshot
                    break
            except ValueError:
                continue

        if not best_snapshot:
            return Decimal("0"), True

        previous_total = _get_owner_total(best_snapshot.get("data", {}), owner)
        change = current_total - previous_total

        return abs(change), change >= 0

    except (json.JSONDecodeError, KeyError, ValueError) as e:
        LOG.debug("Could not calculate 7d net worth change: %s", e)
        return Decimal("0"), True


def _get_latest_price(symbol: str) -> Optional[Decimal]:
    """Get latest price for a symbol from cache.

    Uses centralized PriceCache for efficiency (in-memory with 1-hour TTL).
    """
    return PriceCache.get_latest_price(symbol)


def _angle_to_point(angle: float, radius: float = 95, center: float = 100) -> tuple:
    """Convert angle (degrees) to SVG circle point."""
    rad = math.radians(angle)
    x = center + radius * math.cos(rad)
    y = center + radius * math.sin(rad)
    return round(x, 1), round(y, 1)


def _compute_symbol_insight(symbol: str, symbol_assets, base_ccy: str
                             ) -> Optional[Dict[str, Any]]:
    """Compute insight metrics for a single symbol.

    Args:
        symbol: Stock/ETF symbol
        symbol_assets: List of Asset objects for this symbol
        base_ccy: Base currency for conversion

    Returns:
        Dict with insight metrics, or None if price not available.
    """
    latest_price = _get_latest_price(symbol)
    if latest_price is None:
        return None

    total_shares = sum(a.shares for a in symbol_assets)
    cost_basis = sum(a.shares * a.purchase_price for a in symbol_assets)
    fx_rate = fetch_fx_rate(symbol_assets[0].currency, base_ccy) or Decimal("1")

    current_value = total_shares * latest_price * fx_rate
    cost_basis_conv = cost_basis * fx_rate
    pl_absolute = current_value - cost_basis_conv
    pl_pct = float((pl_absolute / cost_basis_conv * 100)) if cost_basis_conv > 0 else 0.0

    return {
        "symbol": symbol,
        "cost_basis": float(cost_basis_conv),
        "current_value": float(current_value),
        "pl_absolute": float(pl_absolute),
        "pl_pct": pl_pct,
    }




# pylint: disable=too-many-locals,too-many-branches,too-many-statements
def _compute_net_worth_live(data_sources: dict, base_ccy: str,
                             owner_order,
                             fx_rate_cache: Dict[str, Decimal] = None
                             ) -> Dict[str, Dict[str, Decimal]]:
    """Compute net worth per owner (with FX rate caching for speed).

    Args:
        data_sources: Dict with keys 'assets', 'cash', 'properties', 'pensions', 'granted_rsus'
        base_ccy: Base currency for conversion
        owner_order: Ordered list of owner names
        fx_rate_cache: Optional shared FX rate cache dict to reuse across multiple calls

    Returns:
        Dict mapping owner names to net worth breakdown
    """
    if fx_rate_cache is None:
        fx_rate_cache = {}
    assets = data_sources["assets"]
    cash = data_sources["cash"]
    properties = data_sources["properties"]
    pensions = data_sources["pensions"]
    granted_rsus = data_sources["granted_rsus"]

    net_worth_data: Dict[str, Dict[str, Decimal]] = {
        owner: {
            "total": Decimal("0"),
            "investments": Decimal("0"),
            "cash": Decimal("0"),
            "property": Decimal("0"),
            "pensions": Decimal("0"),
            "granted_rsus": Decimal("0"),
        }
        for owner in owner_order
    }

    # Add investment values
    for asset in assets:
        latest_price = _get_latest_price(asset.symbol)
        if latest_price is None:
            continue
        # Ensure owner exists in net_worth_data
        if asset.owner not in net_worth_data:
            net_worth_data[asset.owner] = {
                "total": Decimal("0"),
                "investments": Decimal("0"),
                "cash": Decimal("0"),
                "property": Decimal("0"),
                "pensions": Decimal("0"),
                "granted_rsus": Decimal("0"),
            }
        fx_rate = rate_for_request(asset.currency, base_ccy, fx_rate_cache)
        value = asset.shares * latest_price * fx_rate
        net_worth_data[asset.owner]["investments"] += value
        net_worth_data[asset.owner]["total"] += value

    # Add cash values
    for account in cash:
        # Ensure owner exists in net_worth_data
        if account.owner not in net_worth_data:
            net_worth_data[account.owner] = {
                "total": Decimal("0"),
                "investments": Decimal("0"),
                "cash": Decimal("0"),
                "property": Decimal("0"),
                "pensions": Decimal("0"),
                "granted_rsus": Decimal("0"),
            }
        fx_rate = rate_for_request(account.currency, base_ccy, fx_rate_cache)
        value = account.balance * fx_rate
        net_worth_data[account.owner]["cash"] += value
        net_worth_data[account.owner]["total"] += value

    # Add property values
    for prop in properties:
        fx_rate = rate_for_request(prop.currency, base_ccy, fx_rate_cache)
        value_per_owner = (prop.current_value / len(prop.owners)) * fx_rate
        for owner in prop.owners:
            # Ensure owner exists in net_worth_data
            if owner not in net_worth_data:
                net_worth_data[owner] = {
                    "total": Decimal("0"),
                    "investments": Decimal("0"),
                    "cash": Decimal("0"),
                    "property": Decimal("0"),
                    "pensions": Decimal("0"),
                    "granted_rsus": Decimal("0"),
                }
            net_worth_data[owner]["property"] += value_per_owner
            net_worth_data[owner]["total"] += value_per_owner

    # Add pension values
    for pension in pensions:
        # Ensure owner exists in net_worth_data
        if pension.owner not in net_worth_data:
            net_worth_data[pension.owner] = {
                "total": Decimal("0"),
                "investments": Decimal("0"),
                "cash": Decimal("0"),
                "property": Decimal("0"),
                "pensions": Decimal("0"),
                "granted_rsus": Decimal("0"),
            }
        fx_rate = rate_for_request(pension.currency, base_ccy, fx_rate_cache)
        value = pension.pot_value * fx_rate
        net_worth_data[pension.owner]["pensions"] += value
        net_worth_data[pension.owner]["total"] += value

    # Add granted RSU values
    for rsu in granted_rsus:
        latest_price = _get_latest_price(rsu.symbol)
        if latest_price is None:
            continue
        # Ensure owner exists in net_worth_data
        if rsu.owner not in net_worth_data:
            net_worth_data[rsu.owner] = {
                "total": Decimal("0"),
                "investments": Decimal("0"),
                "cash": Decimal("0"),
                "property": Decimal("0"),
                "pensions": Decimal("0"),
                "granted_rsus": Decimal("0"),
            }
        fx_rate = rate_for_request(rsu.currency, base_ccy, fx_rate_cache)
        value = rsu.shares * latest_price * fx_rate
        net_worth_data[rsu.owner]["granted_rsus"] += value
        net_worth_data[rsu.owner]["total"] += value

    return net_worth_data


def _calculate_symbol_insights(
    assets, base_ccy: str
) -> List[Dict[str, Any]]:
    """Calculate per-symbol insights showing growth metrics.

    Args:
        assets: List of Asset objects from DataStore
        base_ccy: Base currency for conversion

    Returns:
        List of dicts with symbol insights, sorted by absolute gain (descending),
        limited to top 5.
    """
    # Group by symbol
    symbol_groups = defaultdict(list)
    for asset in assets:
        symbol_groups[asset.symbol].append(asset)

    insights = []
    for symbol, symbol_assets in symbol_groups.items():
        insight = _compute_symbol_insight(symbol, symbol_assets, base_ccy)
        if insight:
            insights.append(insight)

    # Sort by absolute gain (descending) and take top 5
    insights.sort(key=lambda x: x["pl_absolute"], reverse=True)
    return insights[:5]


def _generate_financial_health(net_worth_data: dict,
                               owner_order,
                               data_sources: dict,
                               selected_owner: str = None) -> Dict[str, Any]:
    """Generate financial health summary with asset counts and totals.

    Args:
        net_worth_data: Net worth per owner from _compute_net_worth_live
        owner_order: Ordered owner names
        data_sources: Dict with 'assets', 'cash', 'properties', 'pensions', 'granted_rsus'
        selected_owner: If provided, only sum this owner's net worth (for filtered views)

    Returns:
        Dict with total net worth and asset counts by type
    """
    total_nw = Decimal("0")
    # When filtering by owner, only sum that owner's net worth
    if selected_owner:
        if selected_owner in net_worth_data:
            total_nw = net_worth_data[selected_owner]["total"]
    else:
        # When viewing all owners, sum all net worths
        for owner in owner_order:
            if owner in net_worth_data:
                total_nw += net_worth_data[owner]["total"]

    # Count assets by type
    assets = data_sources.get("assets", [])
    cash = data_sources.get("cash", [])
    properties = data_sources.get("properties", [])
    pensions = data_sources.get("pensions", [])
    granted_rsus = data_sources.get("granted_rsus", [])

    # Count stocks and ETFs separately
    stocks_count = sum(1 for a in assets if a.asset_type == "S")
    etfs_count = sum(1 for a in assets if a.asset_type == "E")

    asset_counts = {
        "Stocks": stocks_count,
        "ETFs": etfs_count,
        "Cash": len(cash),
        "Property": len(properties),
        "Pensions": len(pensions),
        "Granted RSUs": len(granted_rsus),
    }

    return {
        "total_net_worth": float(total_nw),
        "asset_counts": asset_counts,
    }


def _generate_insights(data_sources: dict, base_ccy: str,
                       owner_order) -> List[Dict[str, str]]:
    """Generate actionable insights based on portfolio data.

    Args:
        data_sources: Dict with 'assets', 'cash', 'pensions', 'granted_rsus'
        base_ccy: Base currency
        owner_order: Ordered owner names

    Returns:
        List of insight dicts with title, value, icon
    """
    assets = data_sources["assets"]
    cash = data_sources["cash"]
    pensions = data_sources["pensions"]
    granted_rsus = data_sources["granted_rsus"]

    insights_list = []
    fx_cache: Dict[str, Decimal] = {}

    # Calculate total cash
    total_cash = Decimal("0")
    for account in cash:
        fx = rate_for_request(account.currency, base_ccy, fx_cache)
        total_cash += account.balance * fx

    # Calculate total investments
    total_investments = Decimal("0")
    for asset in assets:
        total_investments += Decimal(str(asset.shares * asset.purchase_price))

    # Insight: Lowest cash account
    if cash:
        min_account = min(cash, key=lambda a: a.balance)
        insights_list.append({
            "title": f"Low Balance: {min_account.institution}",
            "value": f"{base_ccy} {min_account.balance:,.0f}",
            "icon": "💰",
            "type": "warning" if min_account.balance < 1000 else "info",
        })

    # Insight: Cash to portfolio ratio
    total_nw = total_investments + total_cash
    if total_nw > 0:
        cash_ratio = float((total_cash / total_nw) * 100)
        if 10 < cash_ratio < 30:
            status = "✓ Healthy"
        elif cash_ratio < 10:
            status = "⚠ Low"
        else:
            status = "ℹ High"
        insights_list.append({
            "title": "Cash Reserve Ratio",
            "value": f"{cash_ratio:.1f}% {status}",
            "icon": "🏦",
            "type": "info",
        })

    # Insight: Total holdings
    insights_list.append({
        "title": "Total Holdings",
        "value": f"{len(assets)} stocks/ETFs",
        "icon": "📊",
        "type": "info",
    })

    # Insight: Pension accounts
    if pensions:
        total_pension = sum(p.pot_value for p in pensions)
        insights_list.append({
            "title": "Total Pension",
            "value": f"{base_ccy} {float(total_pension):,.0f}",
            "icon": "🎯",
            "type": "info",
        })

    # Insight: Count of granted RSUs (already vested)
    if granted_rsus:
        insights_list.append({
            "title": "Granted RSUs",
            "value": f"{len(granted_rsus)} grants held",
            "icon": "📈",
            "type": "highlight",
        })

    # Insight: Retirement countdown
    today = date.today()
    retirement_dates = get_owner_retirement_dates()
    nearest_retirement = None
    nearest_days = float('inf')
    for owner in owner_order:
        ret_date = retirement_dates.get(owner)
        if ret_date and ret_date > today:
            days = (ret_date - today).days
            if days < nearest_days:
                nearest_days = days
                nearest_retirement = (owner, ret_date, days)

    if nearest_retirement:
        owner_name, ret_date, days_left = nearest_retirement
        years = days_left / 365.25
        insights_list.append({
            "title": f"{owner_name}'s Retirement",
            "value": f"{ret_date.strftime('%b %Y')} ({years:.1f}y)",
            "icon": "🎁",
            "type": "info",
        })

    return insights_list[:4]  # Limit to 4 insights


def _load_net_worth_snapshots() -> List[Dict[str, Any]]:
    """Load historical net worth snapshots for trend analysis (90-day history).

    Returns:
        List of snapshots: [{timestamp: ISO8601, data: {owner: {category: value}}}]
    """
    cache_path = Path("data/cache/net_worth.json")
    if not cache_path.exists():
        return []

    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
            return cache.get("snapshots", [])
    except (json.JSONDecodeError, IOError):
        return []


def _calculate_net_worth_trends(snapshots: List[Dict[str, Any]],
                                current_nw: Dict[str, Decimal]) -> Dict[str, Any]:
    """Calculate net worth trends for day/week/month changes.

    Args:
        snapshots: Historical net worth snapshots
        current_nw: Current net worth per owner

    Returns:
        Dict with {day_change, day_pct, week_change, week_pct, month_change, month_pct}
    """
    if not snapshots:
        return {
            "day_change": Decimal("0"),
            "day_pct": 0.0,
            "week_change": Decimal("0"),
            "week_pct": 0.0,
            "month_change": Decimal("0"),
            "month_pct": 0.0,
        }

    # Calculate combined net worth across all owners
    current_total = sum(Decimal(str(v.get("total", 0))) for v in current_nw.values())

    # Find snapshots by age (24h, 7d, 30d ago)
    now = datetime.now()
    nw_24h_ago: Optional[Decimal] = None
    nw_7d_ago: Optional[Decimal] = None
    nw_30d_ago: Optional[Decimal] = None

    for snapshot in reversed(snapshots):
        snap_time = datetime.fromisoformat(snapshot["timestamp"])
        age_days = (now - snap_time).days
        age_hours = (now - snap_time).total_seconds() / 3600

        if age_hours <= 26 and nw_24h_ago is None:  # 24-26 hours
            nw_24h_ago = sum(
                Decimal(str(vals.get("total", 0)))
                for vals in snapshot["data"].values()
            )
        if age_days <= 7 and nw_7d_ago is None:
            nw_7d_ago = sum(
                Decimal(str(vals.get("total", 0)))
                for vals in snapshot["data"].values()
            )
        if age_days <= 30 and nw_30d_ago is None:
            nw_30d_ago = sum(
                Decimal(str(vals.get("total", 0)))
                for vals in snapshot["data"].values()
            )

    # Calculate changes
    def calc_change(old_val: Optional[Decimal]) -> tuple:
        if old_val is None or old_val == 0:
            return (Decimal("0"), 0.0)
        change = current_total - old_val
        pct = float(change / old_val * 100) if old_val > 0 else 0.0
        return (change, pct)

    day_change, day_pct = calc_change(nw_24h_ago)
    week_change, week_pct = calc_change(nw_7d_ago)
    month_change, month_pct = calc_change(nw_30d_ago)

    return {
        "day_change": float(day_change),
        "day_pct": day_pct,
        "week_change": float(week_change),
        "week_pct": week_pct,
        "month_change": float(month_change),
        "month_pct": month_pct,
    }


def _get_networth_timeseries() -> Dict[str, Any]:
    """Load net worth time series data for last 60 days.

    Returns:
        Dict with dates, owners, and values for charting
    """
    timeseries_path = Path("data/cache/networth_over_time.json")
    if not timeseries_path.exists():
        return {"dates": [], "series": {}}

    try:
        with open(timeseries_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # Sort dates and limit to last 60 days
        sorted_dates = sorted(data.keys())[-60:]
        series = {}

        for day_str in sorted_dates:
            day_data = data.get(day_str, {})
            for owner, value in day_data.items():
                if owner not in series:
                    series[owner] = []
                series[owner].append({"date": day_str, "value": value})

        return {"dates": sorted_dates, "series": series}
    except (IOError, json.JSONDecodeError):
        return {"dates": [], "series": {}}


@main_bp.route("/")
def index() -> str:
    """Render the dashboard with portfolio counts, trends, and snazzy visualizations.

    Supports personalized per-owner dashboard via ?owner=Name query parameter.
    Shows "Everyone" by default or filtered view for selected owner.
    """
    all_assets = DataStore().load_all()
    cash = CashStore().load_all()
    properties = PropertyStore().load_all()
    pensions = PensionStore().load_all()
    base_ccy = get_base_currency()
    owner_order = get_owner_order()

    # Get selected owner from query parameter (None = "Everyone")
    selected_owner = request.args.get("owner")

    # Separate regular investments and RSU assets
    assets = [a for a in all_assets if a.asset_type in ("S", "E")]
    granted_rsus = [a for a in all_assets if a.asset_type == "R"]

    # Filter data by owner if selected
    if selected_owner:
        assets = [a for a in assets if a.owner == selected_owner]
        cash = [c for c in cash if c.owner == selected_owner]
        pensions = [p for p in pensions if p.owner == selected_owner]
        granted_rsus = [r for r in granted_rsus if r.owner == selected_owner]
        # Properties: filter if this owner is in the list
        properties = [p for p in properties if selected_owner in p.owners]

    data_sources = {
        "assets": assets,
        "cash": cash,
        "properties": properties,
        "pensions": pensions,
        "granted_rsus": granted_rsus,
    }

    # Create shared FX rate cache for consistency across breakdown and net worth
    fx_rate_cache: Dict[str, Decimal] = {}
    breakdown = holdings_breakdown(data_sources, base_ccy, not selected_owner, fx_rate_cache)
    symbol_insights = _calculate_symbol_insights(assets, base_ccy)

    # Load net worth cache; fallback to live computation if missing
    cached_data, cache_timestamp = _load_net_worth_cache()
    net_worth_data: Dict[str, Dict[str, Decimal]] = {}

    if cached_data:
        # Convert string values back to Decimal
        net_worth_data = {
            owner: {k: Decimal(str(v)) for k, v in vals.items()}
            for owner, vals in cached_data.items()
        }
    else:
        # Cache miss: compute live (with FX rate caching for speed)
        net_worth_data = _compute_net_worth_live(data_sources, base_ccy, owner_order, fx_rate_cache)
        cache_timestamp = None

    # Generate existing dashboard enhancements
    financial_health = _generate_financial_health(net_worth_data,
                                                   owner_order, data_sources,
                                                   selected_owner)
    insights = _generate_insights(data_sources, base_ccy, owner_order)

    # NEW: Snazzy dashboard features (7 features)
    # 1. Calculate retirement readiness gauge
    retirement_readiness = calculate_retirement_readiness(owner_order)

    # 4. Calculate confidence score
    confidence_score = calculate_confidence_score(net_worth_data, data_sources,
                                                  base_ccy, owner_order)

    # Calculate 7-day net worth change (per-owner if filtered)
    weekly_change, is_positive = _get_7d_net_worth_change(selected_owner)

    # Get net worth time series data
    networth_timeseries = _get_networth_timeseries()

    return render_template(
        "index.html",
        missing=current_missing(selected_owner),
        breakdown=breakdown,
        symbol_insights=symbol_insights,
        base_ccy=base_ccy,
        net_worth_data=net_worth_data,
        cache_timestamp=cache_timestamp,
        owner_order=owner_order,
        financial_health=financial_health,
        insights=insights,
        # New snazzy features
        retirement_readiness=retirement_readiness,
        confidence_score=confidence_score,
        # 7-day net worth change
        weekly_change=weekly_change,
        weekly_change_positive=is_positive,
        # Personalized dashboard
        selected_owner=selected_owner,
        # Net worth time series
        networth_timeseries=networth_timeseries,
    )
