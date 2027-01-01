"""Flask Blueprint for Future RSU grant management."""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Mapping, Optional, Tuple

from flask import Blueprint, flash, redirect, render_template, request, url_for

from mymoney.app_config import get_base_currency, get_owner_order
from mymoney.future_rsu_store import FutureRSUStore
from mymoney.models import VALID_CURRENCIES, Asset, FutureRSU
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate

future_rsus_bp = Blueprint("future_rsus", __name__)

_EXCHANGES = ["NASDAQ", "NYSE", "LON", "AMS", "EPA", "XETR", "IBIS2", "NNDX"]


def _form_context() -> dict:
    """Return static dropdown choices shared by add and edit forms."""
    return {
        "exchanges": _EXCHANGES,
        "currencies": VALID_CURRENCIES,
        "owners": get_owner_order(),
    }


def _rsu_from_form(form: Mapping[str, str]) -> Optional[FutureRSU]:
    """Parse a submitted form into a FutureRSU; flash validation errors on failure."""
    try:
        return FutureRSU(
            grant_date=date.fromisoformat(form["date"]),
            description=form["description"].strip(),
            symbol=form["symbol"].strip().upper(),
            exchange=form["exchange"].strip().upper(),
            platform=form["platform"].strip(),
            shares=Decimal(form["shares"]),
            grant_price=Decimal(form["grant_price"]),
            vesting_date=date.fromisoformat(form["vesting_date"]),
            currency=form["currency"].upper(),
            owner=form["owner"].strip(),
        )
    except (ValueError, InvalidOperation, KeyError) as exc:
        flash(str(exc), "error")
        return None


def _group_rsus_by_owner(
    rsus: List[FutureRSU],
) -> Dict[str, List[Tuple[int, FutureRSU]]]:
    """Group RSUs by owner, maintaining original index from full list."""
    owner_order = get_owner_order()
    grouped: Dict[str, List[Tuple[int, FutureRSU]]] = {owner: [] for owner in owner_order}
    for idx, rsu in enumerate(rsus):
        if rsu.owner not in grouped:
            grouped[rsu.owner] = []
        grouped[rsu.owner].append((idx, rsu))
    return grouped


def _vesting_progress(rsus: List[FutureRSU], today: date) -> Dict[str, int]:
    """Return how far each grant is from grant date to vesting date, as 0-100."""
    progress = {}
    for rsu in rsus:
        length = (rsu.vesting_date - rsu.grant_date).days
        elapsed = (today - rsu.grant_date).days
        ratio = elapsed / length if length > 0 else 1
        progress[rsu.id] = round(min(max(ratio, 0), 1) * 100)
    return progress


def _unvested_today(grouped: Dict[str, List[Tuple[int, FutureRSU]]],
                    values: Dict[int, Tuple[Optional[Decimal], Optional[Decimal]]],
                    today: date) -> Dict[str, Decimal]:
    """Worth of the shown grants today and when granted, and what vests within a year.

    Grants without a price are left out of the amounts and counted in "unpriced".
    """
    totals = {"value": Decimal("0"), "at_grant": Decimal("0"), "soon": Decimal("0"),
              "unpriced": 0}
    for idx, rsu in (row for rows in grouped.values() for row in rows):
        value, gain = values[idx]
        if value is None:
            totals["unpriced"] += 1
            continue
        totals["value"] += value
        totals["at_grant"] += value - gain
        if today <= rsu.vesting_date <= today + timedelta(days=365):
            totals["soon"] += value
    return totals


def _get_latest_price(symbol: str) -> Optional[Decimal]:
    """Get the latest price for a symbol from cache.

    Uses centralized PriceCache for efficiency (in-memory with 1-hour TTL).
    """
    return PriceCache.get_latest_price(symbol)


def _compute_current_value_and_pl(rsu: FutureRSU) -> Tuple[Optional[Decimal], Optional[Decimal]]:
    """Compute current value and P&L for an RSU grant.

    Returns:
        (current_value, pl) where both are in base currency, or (None, None) if price unavailable.
    """
    latest_price = _get_latest_price(rsu.symbol)
    if latest_price is None:
        return None, None

    base_ccy = get_base_currency()
    fx_rate = fetch_fx_rate(rsu.currency, base_ccy)
    if fx_rate is None:
        fx_rate = Decimal("1")

    current_value = rsu.shares * latest_price * fx_rate
    grant_value = rsu.shares * rsu.grant_price * fx_rate
    pl = current_value - grant_value

    return current_value, pl


def _project_stock_price(current_price: Decimal, days_until_vesting: int,
                         annual_return: float = 0.05) -> List[Decimal]:
    """Project stock price from today until vesting date.

    Args:
        current_price: Current stock price
        days_until_vesting: Number of days until vesting
        annual_return: Expected annual return (default 5%)

    Returns:
        List of projected prices (one per month until vesting)
    """
    if days_until_vesting <= 0:
        return [current_price]

    projections = [current_price]
    days_remaining = days_until_vesting
    growth_factor = Decimal(str(1 + annual_return))
    daily_return = (growth_factor ** (Decimal("1") / Decimal("365"))) - Decimal("1")

    # Project monthly prices
    while days_remaining > 0:
        days_in_month = min(30, days_remaining)
        next_price = projections[-1] * (Decimal("1") + daily_return * Decimal(str(days_in_month)))
        projections.append(next_price)
        days_remaining -= days_in_month

    return projections


def _project_rsu_values(rsu: FutureRSU, current_price: Optional[Decimal],
                        annual_return: float = 0.05
                        ) -> Tuple[List[Decimal], List[int]]:
    """Project RSU vesting value from today until vesting date.

    Args:
        rsu: FutureRSU object
        current_price: Current stock price (None = use grant price)
        annual_return: Expected annual return (default 5%)

    Returns:
        (values_list, months_list) where values are in base currency, months are count from today
    """
    if current_price is None:
        current_price = rsu.grant_price

    base_ccy = get_base_currency()
    fx_rate = fetch_fx_rate(rsu.currency, base_ccy) or Decimal("1")

    today = date.today()
    days_until_vesting = (rsu.vesting_date - today).days

    if days_until_vesting <= 0:
        # Already vested
        final_value = rsu.shares * current_price * fx_rate
        return [final_value], [0]

    projected_prices = _project_stock_price(current_price, days_until_vesting, annual_return)
    values = [price * rsu.shares * fx_rate for price in projected_prices]
    months = list(range(len(values)))

    return values, months


@future_rsus_bp.route("/future-rsus")
def index() -> str:
    """List all Future RSU grants grouped by owner with optional owner filter."""
    owner_order = get_owner_order()
    selected_owner = request.args.get("owner", "Everyone")

    rsus = FutureRSUStore().load_all()
    grouped = _group_rsus_by_owner(rsus)

    # Filter by selected owner if not "Everyone"
    if selected_owner != "Everyone":
        filtered_grouped: Dict[str, List[Tuple[int, FutureRSU]]] = {}
        if selected_owner in grouped:
            filtered_grouped[selected_owner] = grouped[selected_owner]
        grouped = filtered_grouped

    # Compute current values and P&L for each RSU
    rsu_values: Dict[int, Tuple[Optional[Decimal], Optional[Decimal]]] = {}
    for idx, rsu in enumerate(rsus):
        rsu_values[idx] = _compute_current_value_and_pl(rsu)

    # Include all owners (configured + dynamic from imported data)
    all_owners = sorted(set(owner_order) | set(grouped.keys()))

    return render_template(
        "future_rsus.html",
        grouped_rsus=grouped,
        rsu_values=rsu_values,
        owner_order=all_owners,
        total_rsus=len(rsus),
        base_ccy=get_base_currency(),
        vesting_progress=_vesting_progress(rsus, date.today()),
        today=_unvested_today(grouped, rsu_values, date.today()),
        selected_owner=selected_owner,
    )


@future_rsus_bp.route("/future-rsus/add", methods=["GET", "POST"])
def add():
    """Add a new Future RSU grant."""
    if request.method == "POST":
        rsu = _rsu_from_form(request.form)
        if rsu is not None:
            FutureRSUStore().save_rsu(rsu)
            flash(f"Added {rsu.symbol} RSU grant.", "success")
            return redirect(url_for("future_rsus.index"))
    return render_template(
        "future_rsu_form.html",
        title="Add future RSU",
        action=url_for("future_rsus.add"),
        form=dict(request.form),
        **_form_context(),
    )


@future_rsus_bp.route("/future-rsus/edit/<rsu_id>", methods=["GET", "POST"])
def edit(rsu_id: str):
    """Edit an existing Future RSU grant by UUID."""
    store = FutureRSUStore()
    rsu = store.get_by_id(rsu_id)
    if rsu is None:
        flash("RSU grant not found.", "error")
        return redirect(url_for("future_rsus.index"))
    if request.method == "POST":
        new_rsu = _rsu_from_form(request.form)
        if new_rsu is not None:
            new_rsu.id = rsu.id  # Preserve ID when updating
            store.update(new_rsu)
            flash(f"Updated {new_rsu.symbol} RSU grant.", "success")
            return redirect(url_for("future_rsus.index"))
    form = {
        "date": rsu.grant_date.isoformat(),
        "description": rsu.description,
        "symbol": rsu.symbol,
        "exchange": rsu.exchange,
        "platform": rsu.platform,
        "shares": str(rsu.shares),
        "grant_price": str(rsu.grant_price),
        "vesting_date": rsu.vesting_date.isoformat(),
        "currency": rsu.currency,
        "owner": rsu.owner,
    }
    return render_template(
        "future_rsu_form.html",
        title="Edit future RSU",
        action=url_for("future_rsus.edit", rsu_id=rsu_id),
        form=form,
        rsu=rsu,
        **_form_context(),
    )


@future_rsus_bp.route("/future-rsus/delete/<rsu_id>", methods=["POST"])
def delete(rsu_id: str):
    """Delete a Future RSU grant by UUID."""
    store = FutureRSUStore()
    rsu = store.get_by_id(rsu_id)
    if rsu is not None:
        store.delete(rsu_id)
        flash(f"Deleted {rsu.symbol} RSU grant.", "success")
    else:
        flash("RSU grant not found.", "error")
    return redirect(url_for("future_rsus.index"))


@future_rsus_bp.route("/future-rsus/clone/<rsu_id>", methods=["POST"])
def clone(rsu_id: str):
    """Clone an existing Future RSU grant by UUID."""
    store = FutureRSUStore()
    original = store.get_by_id(rsu_id)
    if original is None:
        flash("RSU grant not found.", "error")
        return redirect(url_for("future_rsus.index"))

    # Create a clone with the same data (new ID auto-generated)
    cloned = FutureRSU(
        grant_date=original.grant_date,
        description=original.description,
        symbol=original.symbol,
        exchange=original.exchange,
        platform=original.platform,
        shares=original.shares,
        grant_price=original.grant_price,
        vesting_date=original.vesting_date,
        currency=original.currency,
        owner=original.owner,
    )

    store.save_rsu(cloned)
    flash(f"Cloned {original.symbol} RSU grant.", "success")
    return redirect(url_for("future_rsus.index"))


@future_rsus_bp.route("/future-rsus/view/<rsu_id>")
def view(rsu_id: str) -> str:
    """Display Future RSU grant details with projected growth chart."""
    store = FutureRSUStore()
    rsu = store.get_by_id(rsu_id)
    if rsu is None:
        flash("RSU grant not found.", "error")
        return redirect(url_for("future_rsus.index"))

    base_ccy = get_base_currency()
    current_value, pl = _compute_current_value_and_pl(rsu)

    # Project values until vesting
    projected_values, months = _project_rsu_values(
        rsu, _get_latest_price(rsu.symbol), annual_return=0.05
    )

    # Calculate summary metrics
    today = date.today()
    days_to_vesting = (rsu.vesting_date - today).days
    months_to_vesting = max(0, days_to_vesting // 30)

    return render_template(
        "future_rsu_view.html",
        rsu=rsu,
        current_value=current_value,
        pl=pl,
        base_ccy=base_ccy,
        projected_values=projected_values,
        projected_months=months,
        days_to_vesting=days_to_vesting,
        months_to_vesting=months_to_vesting,
        today=today,
    )


@future_rsus_bp.route("/future-rsus/mark-vested/<rsu_id>", methods=["POST"])
def mark_vested(rsu_id: str) -> str:
    """Convert a Future RSU to a Granted RSU asset when it vests."""
    future_store = FutureRSUStore()
    future_rsu = future_store.get_by_id(rsu_id)

    if future_rsu is None:
        flash("RSU grant not found.", "error")
        return redirect(url_for("future_rsus.index"))

    # Create an RSU asset (type="R") with the Future RSU data
    rsu_asset = Asset(
        date=future_rsu.vesting_date,
        description=future_rsu.description,
        symbol=future_rsu.symbol,
        exchange=future_rsu.exchange,
        platform=future_rsu.platform,
        shares=future_rsu.shares,
        purchase_price=future_rsu.grant_price,
        currency=future_rsu.currency,
        asset_type="R",
        owner=future_rsu.owner,
    )

    if not future_store.vest(rsu_id, rsu_asset):
        flash("RSU grant not found.", "error")
        return redirect(url_for("future_rsus.index"))

    flash(f"Marked {future_rsu.symbol} as vested. Added to RSU holdings.", "success")
    return redirect(url_for("future_rsus.index"))
