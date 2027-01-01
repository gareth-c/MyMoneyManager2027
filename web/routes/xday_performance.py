"""Flask Blueprint for X-Day Performance analysis reports."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional

from flask import Blueprint, render_template, request

from mymoney.app_config import get_base_currency, get_owner_order
from mymoney.data_store import DataStore
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate

xday_bp = Blueprint("xday", __name__)


def _get_price_on_date(symbol: str, target_date: date) -> Optional[Decimal]:
    """Get price for a symbol on a specific date.

    Args:
        symbol: Stock/ETF symbol
        target_date: Target date for historical price

    Returns:
        Price as Decimal, or None if not available
    """
    instance = PriceCache.get_instance()
    instance._ensure_loaded()  # pylint: disable=protected-access

    # Try daily cache first (more granular)
    if symbol in instance._daily_cache:  # pylint: disable=protected-access
        dates = instance._daily_cache[symbol].get("dates", {})  # pylint: disable=protected-access
        # Find closest date <= target_date
        valid_dates = [d for d in dates.keys() if d <= target_date.isoformat()]
        if valid_dates:
            closest = max(valid_dates)  # Latest valid date
            return Decimal(str(dates[closest]))

    # Fall back to monthly cache
    if symbol in instance._monthly_cache:  # pylint: disable=protected-access
        months = instance._monthly_cache[symbol].get("months", {})  # pylint: disable=protected-access
        month_key = target_date.strftime("%Y-%m-%d")
        if month_key in months:
            return Decimal(str(months[month_key]))

    return None


def _get_latest_price(symbol: str) -> Optional[Decimal]:
    """Get the latest price for a symbol from cache."""
    return PriceCache.get_latest_price(symbol)


def _get_available_symbols(asset_type: str, owner: str) -> List[str]:
    """Get available symbols for given asset type and owner.

    Args:
        asset_type: "S" (Stock) or "E" (ETF)
        owner: Owner name or "Everyone"

    Returns:
        Sorted list of unique symbols
    """
    assets = DataStore().load_all()

    # Filter by type and owner
    filtered = [
        a for a in assets
        if a.asset_type == asset_type
        and (owner in ("Everyone", a.owner))
    ]

    # Deduplicate and sort
    symbols = sorted(set(a.symbol for a in filtered))
    return symbols


def _get_portfolio_value_on_date(
    target_date: date,
    asset_type: str,
    owner: str,
    symbol: str,
    base_ccy: str,
) -> Decimal:
    """Calculate total portfolio value on a specific date using daily prices."""
    value = Decimal("0")

    for asset in DataStore().load_all():
        if (asset.asset_type != asset_type or
            (owner not in ("Everyone", asset.owner)) or
            (symbol not in ("All", asset.symbol)) or
            asset.date > target_date):
            continue

        price = _get_price_on_date(asset.symbol, target_date)
        if price is None:
            price = asset.purchase_price

        fx_rate = fetch_fx_rate(asset.currency, base_ccy) or Decimal("1")
        value += asset.shares * price * fx_rate

    return value


def _cost_of_purchases(first: date, last: date, params: Dict) -> Decimal:
    """Money spent on the selected lots bought between two dates, in the base currency."""
    return sum(
        (asset.shares * asset.purchase_price
         * (fetch_fx_rate(asset.currency, params["base_ccy"]) or Decimal("1"))
         for asset in DataStore().load_all()
         if asset.asset_type == params["asset_type"]
         and params["owner"] in ("Everyone", asset.owner)
         and params["symbol"] in ("All", asset.symbol)
         and first <= asset.date <= last),
        Decimal("0"),
    )


def _compute_weekly_waterfall(params: Dict) -> List[Dict]:
    """Calculate weekly portfolio values for waterfall chart.

    Args:
        params: Dict with asset_type, owner, symbol, start_date, end_date, base_ccy

    Returns:
        List of weekly waterfall values
    """
    weekly_values = []
    current_date = params["start_date"]

    while current_date <= params["end_date"]:
        week_end = min(current_date + timedelta(days=6), params["end_date"])

        opening = _get_portfolio_value_on_date(
            current_date - timedelta(days=1),
            params["asset_type"],
            params["owner"],
            params["symbol"],
            params["base_ccy"],
        )
        closing = _get_portfolio_value_on_date(
            week_end,
            params["asset_type"],
            params["owner"],
            params["symbol"],
            params["base_ccy"],
        )
        bought = _cost_of_purchases(current_date, week_end, params)
        weekly_gain = closing - opening - bought

        weekly_values.append({
            "week_start": current_date.isoformat(),
            "week_end": week_end.isoformat(),
            "opening_balance": float(opening),
            "purchases": float(bought),
            "growth": float(weekly_gain) if weekly_gain > 0 else 0.0,
            "loss": float(weekly_gain) if weekly_gain < 0 else 0.0,
            "closing_balance": float(closing),
        })

        current_date = week_end + timedelta(days=1)

    return weekly_values


@xday_bp.route("/reports/x-day-performance")
def xday_performance() -> str:
    """Display investment performance over a configurable time period.

    Query parameters:
    - weeks: 1, 4, 8, or 12 (default 4)
    - asset_type: S or E (default S for Stocks)
    - owner: Owner name or "Everyone" (default Everyone)
    - symbol: Symbol or "All" (default All)

    Returns:
        HTML with waterfall chart showing weekly performance progression
    """
    asset_type = request.args.get("asset_type", "S").upper()
    owner = request.args.get("owner", "Everyone")
    symbol = request.args.get("symbol", "All")
    weeks = int(request.args.get("weeks", 4))

    base_ccy = get_base_currency()
    end_date = date.today()
    start_date = end_date - timedelta(weeks=weeks)

    # Calculate weekly waterfall progression
    weekly_values = _compute_weekly_waterfall({
        "asset_type": asset_type,
        "owner": owner,
        "symbol": symbol,
        "start_date": start_date,
        "end_date": end_date,
        "base_ccy": base_ccy,
    })

    # Calculate overall metrics
    if weekly_values:
        opening_val = Decimal(str(weekly_values[0]["opening_balance"]))
        closing_val = Decimal(str(weekly_values[-1]["closing_balance"]))
    else:
        opening_val = Decimal("0")
        closing_val = Decimal("0")
    bought = sum((Decimal(str(w["purchases"])) for w in weekly_values), Decimal("0"))
    total_gain = closing_val - opening_val - bought
    invested = opening_val + bought
    return_pct = float(total_gain / invested * 100) if invested > 0 else 0.0

    return render_template(
        "xday_performance.html",
        weeks_selected=weeks,
        asset_type=asset_type,
        asset_type_label="Stocks" if asset_type == "S" else "ETFs",
        owner_selected=owner,
        symbol_selected=symbol,
        available_symbols=_get_available_symbols(asset_type, owner),
        owner_order=get_owner_order(),
        base_ccy=base_ccy,
        weekly_data=weekly_values,
        opening_value=float(opening_val),
        purchases=float(bought),
        unrealized_gain=float(total_gain),
        closing_value=float(closing_val),
        total_return_pct=return_pct,
        time_range={
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
        },
    )


def create_blueprint():
    """Create and return the xday performance blueprint for registration."""
    return xday_bp
