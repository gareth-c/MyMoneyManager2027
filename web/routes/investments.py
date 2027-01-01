"""Flask Blueprint for investment lot management (stocks and ETFs)."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Mapping, Optional, Tuple

from flask import Blueprint, flash, redirect, render_template, request, url_for

from mymoney.app_config import (
    get_base_currency,
    get_owner_order,
    get_capital_gains_tax_percentage,
    get_income_tax_percentage,
)
from mymoney.data_store import DataStore
from mymoney.models import ASSET_TYPE_LABELS, VALID_CURRENCIES, Asset
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate

investments_bp = Blueprint("investments", __name__)

_EXCHANGES = ["NASDAQ", "NYSE", "LON", "AMS", "EPA", "XETR", "IBIS2", "NNDX"]


def _form_context() -> dict:
    """Return static dropdown choices shared by add and edit forms."""
    return {
        "exchanges": _EXCHANGES,
        "currencies": VALID_CURRENCIES,
        "types": ASSET_TYPE_LABELS,
        "owners": get_owner_order(),
    }


def _asset_from_form(form: Mapping[str, str]) -> Optional[Asset]:
    """Parse a submitted form into an Asset; flash validation errors on failure."""
    try:
        return Asset(
            date=date.fromisoformat(form["date"]),
            description=form["description"].strip(),
            symbol=form["symbol"].strip().upper(),
            exchange=form["exchange"].strip().upper(),
            platform=form["platform"].strip(),
            shares=Decimal(form["shares"]),
            purchase_price=Decimal(form["purchase_price"]),
            currency=form["currency"].upper(),
            asset_type=form["asset_type"].upper(),
            owner=form["owner"].strip(),
            isin=form.get("isin", "").strip().upper(),
        )
    except (ValueError, InvalidOperation, KeyError) as exc:
        flash(str(exc), "error")
        return None


def _filter_assets_by_owner(assets: List[Asset], selected_owner: str) -> List[Asset]:
    """Filter assets by owner; return all if selected_owner is 'Everyone'."""
    if selected_owner == "Everyone":
        return assets
    return [a for a in assets if a.owner == selected_owner]


def _compute_asset_values_and_tax(
    assets: List[Asset], base_ccy: str, cap_gains_tax_pct: Decimal
) -> Tuple[Dict[int, Tuple[Optional[Decimal], Optional[Decimal]]],
           Dict[int, Optional[Decimal]]]:
    """Compute current values, P&L, and post-tax values for all assets."""
    asset_values: Dict[int, Tuple[Optional[Decimal], Optional[Decimal]]] = {}
    for idx, asset in enumerate(assets):
        asset_values[idx] = _compute_current_value_and_pl(asset)

    post_tax_values = _compute_post_tax_values_dict(
        assets, asset_values, base_ccy, cap_gains_tax_pct
    )
    return asset_values, post_tax_values


def _get_latest_price(symbol: str) -> Optional[Decimal]:
    """Get the latest price for a symbol from cache.

    Uses centralized PriceCache for efficiency (in-memory with 1-hour TTL).
    """
    return PriceCache.get_latest_price(symbol)


def _compute_current_value_and_pl(asset: Asset) -> Tuple[Optional[Decimal], Optional[Decimal]]:
    """Compute current value and P&L (profit/loss) for an investment.

    Returns:
        (current_value, pl) where both are in base currency, or (None, None) if price unavailable.
    """
    latest_price = _get_latest_price(asset.symbol)
    if latest_price is None:
        return None, None

    base_ccy = get_base_currency()
    fx_rate = fetch_fx_rate(asset.currency, base_ccy)
    if fx_rate is None:
        fx_rate = Decimal("1")

    current_value = asset.shares * latest_price * fx_rate
    cost_basis = asset.shares * asset.purchase_price * fx_rate
    pl = current_value - cost_basis

    return current_value, pl


def _compute_post_tax_value(current_value: Optional[Decimal], cost_basis: Decimal,
                            tax_percentage: float) -> Optional[Decimal]:
    """Compute post-tax value of an investment after capital gains tax.

    Args:
        current_value: Current investment value
        cost_basis: Original cost basis of the investment
        tax_percentage: Capital gains tax rate (0-100)

    Returns:
        Post-tax value: cost_basis + gain × (1 - tax_rate), or None if current_value is None.
    """
    if current_value is None:
        return None
    gain = current_value - cost_basis
    if gain <= 0:
        # No gain, no tax owed
        return current_value
    tax_rate = Decimal(str(tax_percentage)) / Decimal("100")
    tax_owed = gain * tax_rate
    return current_value - tax_owed


def _compute_post_tax_values_dict(
    assets: List[Asset],
    asset_values: Dict[int, Tuple[Optional[Decimal], Optional[Decimal]]],
    base_ccy: str,
    cap_gains_tax_pct: float,
) -> Dict[int, Optional[Decimal]]:
    """Compute post-tax values for all investments.

    Args:
        assets: List of all assets
        asset_values: Dict of (current_value, pl) tuples by asset index
        base_ccy: Base currency for FX conversion
        cap_gains_tax_pct: Capital gains tax percentage

    Returns:
        Dict mapping asset index to post-tax value (or None if unavailable).
    """
    post_tax = {}
    for idx, asset in enumerate(assets):
        current_val, _ = asset_values[idx]
        cost_basis = asset.shares * asset.purchase_price
        fx_rate = fetch_fx_rate(asset.currency, base_ccy) or Decimal("1")
        cost_basis_converted = cost_basis * fx_rate
        post_tax[idx] = _compute_post_tax_value(
            current_val, cost_basis_converted, cap_gains_tax_pct
        )
    return post_tax


def _compute_holdings_by_institution(  # pylint: disable=too-many-locals
    assets: List[Asset],
    asset_values: Dict[int, Tuple[Optional[Decimal], Optional[Decimal]]],
    base_ccy: str,
    original_indices: Optional[Dict[int, int]] = None,
) -> List[Dict]:
    """Aggregate investments by institution and symbol with cost basis, market value, etc.

    Args:
        assets: List of assets to analyze
        asset_values: Dict mapping original indices to (current_value, pl) tuples
        base_ccy: Base currency for FX conversion
        original_indices: Optional dict mapping position in assets list to original index

    Returns:
        List of dicts with aggregated holdings: institution, symbol, cost_basis, market_value,
        total_shares, avg_price, unrealized_pl
    """
    # Group by (institution, symbol)
    holdings: Dict[Tuple[str, str], Dict] = {}

    for pos, asset in enumerate(assets):
        orig_idx = original_indices[pos] if original_indices else pos
        fx_rate = fetch_fx_rate(asset.currency, base_ccy) or Decimal("1")
        cost = asset.shares * asset.purchase_price * fx_rate
        current_val, pl = asset_values.get(orig_idx, (None, None))

        key = (asset.platform, asset.symbol)
        if key not in holdings:
            holdings[key] = {
                "institution": asset.platform,
                "symbol": asset.symbol,
                "total_shares": Decimal("0"),
                "cost_basis": Decimal("0"),
                "market_value": Decimal("0"),
                "pl": Decimal("0"),
            }

        holdings[key]["total_shares"] += asset.shares
        holdings[key]["cost_basis"] += cost
        if current_val is not None:
            holdings[key]["market_value"] += current_val
            if pl is not None:
                holdings[key]["pl"] += pl
        else:
            holdings[key]["market_value"] += cost

    # Convert to list and compute derived metrics
    result = []
    for holding in holdings.values():
        total_shares = holding["total_shares"]
        avg_price = (holding["cost_basis"] / total_shares
                     if total_shares > 0 else Decimal("0"))
        result.append({
            "institution": holding["institution"],
            "symbol": holding["symbol"],
            "total_shares": total_shares,
            "cost_basis": holding["cost_basis"],
            "market_value": holding["market_value"],
            "avg_price": avg_price,
            "unrealized_pl": holding["pl"],
        })

    # Sort by institution, then symbol
    result.sort(key=lambda x: (x["institution"], x["symbol"]))
    return result

@investments_bp.route("/investments/add", methods=["GET", "POST"])
def add():
    """Add a new investment lot."""
    if request.method == "POST":
        asset = _asset_from_form(request.form)
        if asset is not None:
            DataStore().save_asset(asset)
            flash(f"Added {asset.symbol} investment.", "success")
            return redirect(url_for("investments.stocks"))
    return render_template(
        "investment_form.html",
        title="Add investment",
        action=url_for("investments.add"),
        form=dict(request.form),
        **_form_context(),
    )


@investments_bp.route("/investments/edit/<asset_id>", methods=["GET", "POST"])
def edit(asset_id: str):
    """Edit an existing investment lot by UUID."""
    store = DataStore()
    asset = store.get_by_id(asset_id)
    if asset is None:
        flash("Investment not found.", "error")
        return redirect(url_for("investments.stocks"))
    if request.method == "POST":
        new_asset = _asset_from_form(request.form)
        if new_asset is not None:
            new_asset.id = asset.id  # Preserve ID when updating
            store.update(new_asset)
            flash(f"Updated {new_asset.symbol} investment.", "success")
            return redirect(url_for("investments.stocks"))
    form = {
        "date": asset.date.isoformat(), "description": asset.description,
        "symbol": asset.symbol, "exchange": asset.exchange, "platform": asset.platform,
        "shares": str(asset.shares), "purchase_price": str(asset.purchase_price),
        "currency": asset.currency, "asset_type": asset.asset_type, "owner": asset.owner,
        "isin": asset.isin,
    }
    return render_template(
        "investment_form.html",
        title="Edit investment",
        action=url_for("investments.edit", asset_id=asset_id),
        form=form,
        asset=asset,
        **_form_context(),
    )


@investments_bp.route("/investments/delete/<asset_id>", methods=["POST"])
def delete(asset_id: str):
    """Delete an investment lot by UUID."""
    store = DataStore()
    asset = store.get_by_id(asset_id)
    if asset is not None:
        store.delete(asset_id)
        flash(f"Deleted {asset.symbol} investment.", "success")
    else:
        flash("Investment not found.", "error")
    return redirect(url_for("investments.stocks"))


def _filter_assets_by_type(assets: List[Asset], asset_type: str) -> List[Asset]:
    """Filter assets by type (S for stocks, E for ETFs)."""
    if asset_type not in ("S", "E"):
        return assets
    return [a for a in assets if a.asset_type == asset_type]


def _create_holding_from_asset(asset: Asset) -> dict:
    """Create a holding dict from an Asset.

    Args:
        asset: Asset object

    Returns:
        Dict with holding structure
    """
    source_type_map = {'S': 'stock', 'E': 'etf', 'R': 'rsu'}
    return {
        'source_type': source_type_map.get(asset.asset_type, 'stock'),
        'asset_id': asset.id,
        'date': asset.date,
        'symbol': asset.symbol,
        'platform': asset.platform,
        'shares': asset.shares,
        'price': asset.purchase_price,
        'currency': asset.currency,
        'owner': asset.owner,
        'asset_type': asset.asset_type,
    }


def _group_holdings_by_owner(
    holdings: List[dict],
) -> Dict[str, List[dict]]:
    """Group holdings by owner.

    Returns:
        Dict mapping owner to list of holdings
    """
    owner_order = get_owner_order()
    grouped: Dict[str, List[dict]] = {owner: [] for owner in owner_order}

    for holding in holdings:
        owner = holding['owner']
        if owner not in grouped:
            grouped[owner] = []
        grouped[owner].append(holding)

    return grouped


def _compute_unified_holding_values(  # pylint: disable=too-many-locals
    filtered_holdings: List[dict],
    assets: List[Asset],
    base_ccy: str,
    cap_gains_tax_pct: float,
    income_tax_pct: float,
) -> Tuple[Dict[str, Tuple[Optional[Decimal], Optional[Decimal]]],
           Dict[str, Optional[Decimal]]]:
    """Compute current values and post-tax values for unified holdings.

    Args:
        filtered_holdings: List of holdings to compute values for
        assets: List of all assets (including RSUs with type='R')
        base_ccy: Base currency for FX conversion
        cap_gains_tax_pct: Capital gains tax percentage
        income_tax_pct: Income tax percentage

    Returns:
        (holding_values, holding_post_tax) dicts keyed by asset_id
    """
    # Build asset lookup map by ID
    asset_by_id = {a.id: a for a in assets}

    holding_values: Dict[str, Tuple[Optional[Decimal], Optional[Decimal]]] = {}
    holding_post_tax: Dict[str, Optional[Decimal]] = {}

    for holding in filtered_holdings:
        asset_id = holding['asset_id']
        asset = asset_by_id[asset_id]
        current_val, pl = _compute_current_value_and_pl(asset)
        holding_values[asset_id] = (current_val, pl)

        # Determine tax rate based on asset type
        if asset.asset_type == 'R':
            # RSU: use income tax on current value
            tax_pct = income_tax_pct
            cost_basis = Decimal("0")
        else:
            # Stock/ETF: use capital gains tax
            tax_pct = cap_gains_tax_pct
            cost_basis = asset.shares * asset.purchase_price

        if current_val is not None:
            fx_rate = fetch_fx_rate(asset.currency, base_ccy) or Decimal("1")
            cost_basis_converted = cost_basis * fx_rate
            holding_post_tax[asset_id] = _compute_post_tax_value(
                current_val, cost_basis_converted, tax_pct
            )

    return holding_values, holding_post_tax


def _compute_unified_insights(  # pylint: disable=too-many-locals
    filtered_holdings: List[dict],
    holding_values: Dict[str, Tuple[Optional[Decimal], Optional[Decimal]]],
    base_ccy: str,
) -> Tuple[Decimal, Decimal, Decimal, Dict[str, Dict[str, Decimal]], Optional[Tuple[str, Decimal]]]:
    """Compute insight metrics for unified holdings.

    Returns:
        (total_value, total_cost_basis, total_pl, value_by_inst, top_performer)
    """
    total_value = Decimal("0")
    total_cost_basis = Decimal("0")
    total_pl = Decimal("0")
    value_by_inst: Dict[str, Dict[str, Decimal]] = {}
    top_performer: Optional[Tuple[str, Decimal]] = None
    top_performer_pl = Decimal("-999999999")

    for holding in filtered_holdings:
        asset_id = holding['asset_id']
        current_val, pl = holding_values.get(asset_id, (None, None))
        fx_rate = fetch_fx_rate(holding['currency'], base_ccy) or Decimal("1")
        cost = holding['shares'] * holding['price'] * fx_rate
        value_for_inst = current_val if current_val else cost

        total_cost_basis += cost
        if current_val is not None:
            total_value += current_val
            if pl is not None:
                total_pl += pl
                if pl > top_performer_pl:
                    top_performer_pl = pl
                    top_performer = (holding['symbol'], pl)
        else:
            total_value += cost

        platform = holding['platform']
        if platform not in value_by_inst:
            value_by_inst[platform] = {"value": Decimal("0"), "growth": Decimal("0")}
        value_by_inst[platform]["value"] += value_for_inst
        if pl is not None:
            value_by_inst[platform]["growth"] += pl

    return total_value, total_cost_basis, total_pl, value_by_inst, top_performer


def _create_holdings_by_type(assets: List[Asset], asset_types: str) -> List[dict]:
    """Create holdings list filtered by asset types.

    Args:
        assets: List of all assets
        asset_types: String of asset types to include (e.g., 'S' for stocks, 'SR' for stocks+RSUs)

    Returns:
        List of holding dicts matching the specified asset types
    """
    all_holdings = []
    for asset in assets:
        if asset.asset_type in asset_types:
            holding = _create_holding_from_asset(asset)
            all_holdings.append(holding)
    return all_holdings


def _owner_values(
    grouped: Dict[str, List[dict]],
    holding_values: Dict[str, Tuple[Optional[Decimal], Optional[Decimal]]],
    base_ccy: str,
) -> Dict[str, Decimal]:
    """Total each owner's holdings, using cost where no price is available."""
    totals = {}
    for owner, holdings in grouped.items():
        total = Decimal("0")
        for holding in holdings:
            value = holding_values.get(holding["asset_id"], (None, None))[0]
            if value is None:
                fx_rate = fetch_fx_rate(holding["currency"], base_ccy) or Decimal("1")
                value = holding["shares"] * holding["price"] * fx_rate
            total += value
        totals[owner] = total
    return totals


def _spark_points(prices: List[float]) -> str:
    """SVG polyline points for a small price line in a 100 by 28 box."""
    if len(prices) < 2:
        return ""
    low, spread = min(prices), (max(prices) - min(prices)) or 1
    step = 100 / (len(prices) - 1)
    return " ".join(
        f"{i * step:.1f},{26 - (price - low) / spread * 24:.1f}" for i, price in enumerate(prices)
    )


def _summarise_by_symbol(
    holdings: List[dict],
    holding_values: Dict[str, Tuple[Optional[Decimal], Optional[Decimal]]],
) -> List[dict]:
    """One row per symbol, largest first: value, gain, share and 12 months of prices.

    Lots without a price are left out, as there is nothing to compare.
    """
    rows: Dict[str, dict] = {}
    for holding in holdings:
        value, gain = holding_values.get(holding['asset_id'], (None, None))
        if value is None or gain is None:
            continue
        row = rows.setdefault(holding['symbol'], {
            "symbol": holding['symbol'], "value": Decimal("0"), "gain": Decimal("0"),
        })
        row["value"] += value
        row["gain"] += gain

    total = sum((row["value"] for row in rows.values()), Decimal("0"))
    for row in rows.values():
        cost = row["value"] - row["gain"]
        prices = PriceCache.get_recent_prices(row["symbol"])
        row["gain_pct"] = float(row["gain"] / cost * 100) if cost > 0 else None
        row["share"] = float(row["value"] / total * 100) if total > 0 else 0.0
        row["spark"] = _spark_points(prices)
        row["year_pct"] = (
            (prices[-1] / prices[0] - 1) * 100 if len(prices) > 1 and prices[0] else None
        )
    return sorted(rows.values(), key=lambda row: row["value"], reverse=True)


@investments_bp.route("/investments_stocks")
def stocks() -> str:  # pylint: disable=too-many-locals
    """List stocks and RSU assets grouped by owner with optional owner filter."""
    assets = DataStore().load_all()
    owner_order = get_owner_order()
    base_ccy = get_base_currency()
    cap_gains_tax_pct = get_capital_gains_tax_percentage()
    income_tax_pct = get_income_tax_percentage()
    selected_owner = request.args.get("owner", "Everyone")

    # Create holdings list (stocks + RSUs, type S or R)
    all_holdings = _create_holdings_by_type(assets, 'SR')

    # Filter by owner
    if selected_owner != "Everyone":
        filtered_holdings = [h for h in all_holdings if h['owner'] == selected_owner]
    else:
        filtered_holdings = all_holdings

    # Group by owner
    grouped_holdings = _group_holdings_by_owner(filtered_holdings)

    # Compute values
    holding_values, holding_post_tax = _compute_unified_holding_values(
        filtered_holdings, assets, base_ccy, cap_gains_tax_pct, income_tax_pct
    )

    # Compute insights
    total_value, total_cost_basis, total_pl, value_by_inst, top_performer = (
        _compute_unified_insights(filtered_holdings, holding_values, base_ccy)
    )

    # Include all owners (configured + dynamic from imported data)
    all_owners = sorted(set(owner_order) | set(grouped_holdings.keys()))

    return render_template(
        "investments.html",
        grouped_holdings=grouped_holdings,
        holding_values=holding_values,
        holding_post_tax=holding_post_tax,
        owner_values=_owner_values(grouped_holdings, holding_values, base_ccy),
        owner_order=all_owners,
        selected_owner=selected_owner,
        total_holdings=len(filtered_holdings),
        base_ccy=base_ccy,
        capital_gains_tax_percentage=cap_gains_tax_pct,
        income_tax_percentage=income_tax_pct,
        total_value=total_value,
        total_cost_basis=total_cost_basis,
        total_pl=total_pl,
        institution_breakdown=value_by_inst,
        top_performer=top_performer,
        by_symbol=_summarise_by_symbol(filtered_holdings, holding_values),
        page_title="Stocks & RSUs",
    )


@investments_bp.route("/investments_etfs")
def etfs() -> str:  # pylint: disable=too-many-locals
    """List all ETF investments grouped by owner with optional owner filter."""
    assets = DataStore().load_all()
    owner_order = get_owner_order()
    base_ccy = get_base_currency()
    cap_gains_tax_pct = get_capital_gains_tax_percentage()
    selected_owner = request.args.get("owner", "Everyone")

    # Create holdings list (ETFs only, type E)
    all_holdings = _create_holdings_by_type(assets, 'E')

    # Filter by owner
    if selected_owner != "Everyone":
        filtered_holdings = [h for h in all_holdings if h['owner'] == selected_owner]
    else:
        filtered_holdings = all_holdings

    # Group by owner
    grouped_holdings = _group_holdings_by_owner(filtered_holdings)

    # Compute values
    holding_values, holding_post_tax = _compute_unified_holding_values(
        filtered_holdings, assets, base_ccy, cap_gains_tax_pct, 0.0
    )

    # Compute insights
    total_value, total_cost_basis, total_pl, value_by_inst, top_performer = (
        _compute_unified_insights(filtered_holdings, holding_values, base_ccy)
    )

    # Include all owners (configured + dynamic from imported data)
    all_owners = sorted(set(owner_order) | set(grouped_holdings.keys()))

    return render_template(
        "investments.html",
        grouped_holdings=grouped_holdings,
        holding_values=holding_values,
        holding_post_tax=holding_post_tax,
        owner_values=_owner_values(grouped_holdings, holding_values, base_ccy),
        owner_order=all_owners,
        selected_owner=selected_owner,
        total_holdings=len(filtered_holdings),
        base_ccy=base_ccy,
        capital_gains_tax_percentage=cap_gains_tax_pct,
        income_tax_percentage=0.0,
        total_value=total_value,
        total_cost_basis=total_cost_basis,
        total_pl=total_pl,
        institution_breakdown=value_by_inst,
        top_performer=top_performer,
        by_symbol=_summarise_by_symbol(filtered_holdings, holding_values),
        page_title="ETFs",
    )



def _process_asset_for_insights(
    asset: Asset, orig_idx: int, asset_values: Dict, base_ccy: str
) -> Tuple[Decimal, Optional[Decimal], Optional[Decimal], Decimal]:
    """Process single asset for insights calculation.

    Returns: (cost, current_val, pl, value_for_inst)
    """
    current_val, pl = asset_values.get(orig_idx, (None, None))
    fx_rate = fetch_fx_rate(asset.currency, base_ccy) or Decimal("1")
    cost = asset.shares * asset.purchase_price * fx_rate
    value_for_inst = current_val if current_val else cost
    return cost, current_val, pl, value_for_inst


def _compute_investment_insights(  # pylint: disable=too-many-locals
    assets: List[Asset],
    asset_values: Dict[int, Tuple[Optional[Decimal], Optional[Decimal]]],
    base_ccy: str,
    original_indices: Optional[Dict[int, int]] = None,
) -> Tuple[Decimal, Decimal, Decimal, Dict[str, Dict[str, Decimal]], Optional[Tuple[str, Decimal]]]:
    """Compute insight metrics for investments dashboard.

    Args:
        assets: List of assets to analyze
        asset_values: Dict mapping original indices to (current_value, pl) tuples
        base_ccy: Base currency for FX conversion
        original_indices: Optional dict mapping position in assets list to original index

    Returns:
        (total_value, total_cost_basis, total_pl, institution_breakdown, top_performer)
        where institution_breakdown is {platform: {value: Decimal, growth: Decimal}}
    """
    total_value = Decimal("0")
    total_cost_basis = Decimal("0")
    total_pl = Decimal("0")
    institution_breakdown: Dict[str, Dict[str, Decimal]] = {}
    top_performer: Optional[Tuple[str, Decimal]] = None
    top_performer_pl = Decimal("-999999999")

    for pos, asset in enumerate(assets):
        orig_idx = original_indices[pos] if original_indices else pos
        cost, current_val, pl, value_for_inst = _process_asset_for_insights(
            asset, orig_idx, asset_values, base_ccy
        )

        total_cost_basis += cost
        if current_val is not None:
            total_value += current_val
            if pl is not None:
                total_pl += pl
                if pl > top_performer_pl:
                    top_performer_pl = pl
                    top_performer = (asset.symbol, pl)
        else:
            total_value += cost

        if asset.platform not in institution_breakdown:
            institution_breakdown[asset.platform] = {"value": Decimal("0"), "growth": Decimal("0")}
        institution_breakdown[asset.platform]["value"] += value_for_inst
        if pl is not None:
            institution_breakdown[asset.platform]["growth"] += pl

    return total_value, total_cost_basis, total_pl, institution_breakdown, top_performer


def _compute_mom_data(
    symbol: str, purchase_date: date
) -> Tuple[List[str], List[float], List[float]]:
    """Compute month-over-month data for a symbol from purchase date onwards."""
    # Get monthly price cache directly from PriceCache singleton
    instance = PriceCache.get_instance()
    instance._ensure_loaded()  # pylint: disable=protected-access
    if symbol not in instance._monthly_cache:  # pylint: disable=protected-access
        return [], [], []

    symbol_data = instance._monthly_cache[symbol]  # pylint: disable=protected-access
    months = symbol_data.get("months", {})
    if not months:
        return [], [], []

    # Filter months from purchase date onwards, sorted
    sorted_months = sorted(
        (m, p) for m, p in months.items() if m >= purchase_date.isoformat()[:7]
    )

    if not sorted_months:
        return [], [], []

    labels = []
    prices = []
    mom_pct = []
    prev_price = None

    for month_str, price in sorted_months:
        labels.append(month_str)
        prices.append(float(price))
        if prev_price is not None:
            pct_change = ((float(price) - prev_price) / prev_price) * 100
            mom_pct.append(round(pct_change, 2))
        else:
            mom_pct.append(0.0)
        prev_price = float(price)

    return labels, prices, mom_pct


def _compute_yoy_data(
    symbol: str, purchase_date: date
) -> Tuple[List[str], List[float], List[float]]:
    """Compute year-over-year data for a symbol from purchase year onwards."""
    # Get monthly price cache directly from PriceCache singleton
    instance = PriceCache.get_instance()
    instance._ensure_loaded()  # pylint: disable=protected-access
    if symbol not in instance._monthly_cache:  # pylint: disable=protected-access
        return [], [], []

    months = instance._monthly_cache[symbol].get("months", {})  # pylint: disable=protected-access
    if not months:
        return [], [], []

    # Extract December year-end prices from purchase year onwards
    purchase_year = purchase_date.year
    year_prices = {}

    for month_str, price in months.items():
        try:
            year, month = int(month_str[:4]), int(month_str[5:7])
            if year >= purchase_year and month == 12:
                year_prices[year] = float(price)
        except (ValueError, IndexError):
            continue

    if not year_prices:
        return [], [], []

    # Generate output lists from sorted years
    labels = []
    prices = []
    yoy_pct = []
    prev_price = None

    for year in sorted(year_prices.keys()):
        price = year_prices[year]
        labels.append(str(year))
        prices.append(price)
        yoy_pct.append(
            round(((price - prev_price) / prev_price) * 100, 2)
            if prev_price is not None
            else 0.0
        )
        prev_price = price

    return labels, prices, yoy_pct


@investments_bp.route("/investments/view/<asset_id>")
def view(asset_id: str):
    """View detailed information for a single investment lot."""
    store = DataStore()
    asset = store.get_by_id(asset_id)
    if asset is None:
        flash("Investment not found.", "error")
        return redirect(url_for("investments.stocks"))

    labels, prices, mom_pct = _compute_mom_data(asset.symbol, asset.date)
    yoy_labels, yoy_prices, yoy_pct = _compute_yoy_data(asset.symbol, asset.date)

    # Compute current value in asset currency
    latest_price = _get_latest_price(asset.symbol)
    base_ccy = get_base_currency()
    fx_rate = fetch_fx_rate(asset.currency, base_ccy)
    if fx_rate is None:
        fx_rate = Decimal("1")

    current_value = None
    if latest_price is not None:
        # Current value in asset currency
        current_value = asset.shares * latest_price

    return render_template(
        "investment_view.html",
        asset=asset,
        current_value=current_value,
        fx_rate=fx_rate,
        base_ccy=base_ccy,
        chart_labels=labels,
        chart_prices=prices,
        chart_mom=mom_pct,
        yoy_labels=yoy_labels,
        yoy_prices=yoy_prices,
        yoy_pct=yoy_pct,
    )
