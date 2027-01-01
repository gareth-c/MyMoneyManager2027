"""Flask Blueprint for financial reports and analysis."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from flask import Blueprint, render_template, request

from mymoney.app_config import (
    get_all_users,
    get_base_currency,
    get_deemed_disposal_tax_percentage,
    get_inflation_percentage,
    get_owner_order,
    get_owner_retirement_dates,
    get_pension_target_age,
)
from mymoney.breakdown import holdings_breakdown
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.pension_model import Pension
from mymoney.pension_store import PensionStore
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate
from mymoney.property_store import PropertyStore

reports_bp = Blueprint("reports", __name__)


def _get_latest_price(symbol: str) -> Optional[Decimal]:
    """Get the latest price for a symbol from cache.

    Uses centralized PriceCache for efficiency (in-memory with 1-hour TTL).
    """
    return PriceCache.get_latest_price(symbol)


def _calculate_years_until_depletion_with_inflation(
    initial_balance: Decimal,
    annual_withdrawal: Decimal,
    inflation_rate: float,
) -> float:
    """Calculate years until pension depletes with inflation-adjusted withdrawals.

    Args:
        initial_balance: Starting pension balance
        annual_withdrawal: Initial annual withdrawal amount (6%)
        inflation_rate: Annual inflation percentage (e.g., 2.0 for 2%)

    Returns:
        Years until balance reaches zero (rounded to 1 decimal)
    """
    if initial_balance <= 0:
        return 0

    balance = float(initial_balance)
    withdrawal = float(annual_withdrawal)
    growth_rate = 0.05
    inflation_multiplier = 1.0 + (inflation_rate / 100.0)
    years = 0

    while balance > 0 and years < 200:
        # Withdrawal grows by inflation each year
        balance = balance * (1 + growth_rate) - withdrawal
        withdrawal *= inflation_multiplier
        years += 1

    return round(years, 1)


def _calculate_real_purchasing_power(
    nominal_value: Decimal, years_ahead: float, inflation_rate: float
) -> Decimal:
    """Calculate real purchasing power (in today's money) of future value.

    Args:
        nominal_value: Future nominal value
        years_ahead: Number of years in the future
        inflation_rate: Annual inflation percentage (e.g., 2.0 for 2%)

    Returns:
        Real value in today's money
    """
    if nominal_value <= 0:
        return Decimal("0")

    inflation_multiplier = 1.0 + (inflation_rate / 100.0)
    real_value = float(nominal_value) / (inflation_multiplier ** years_ahead)
    return Decimal(str(round(real_value, 2)))


def _build_owner_analysis(
    pensions_list: List[Pension], retirement_date, today: date, inflation_rate: float
) -> Dict:
    """Build 6% rule analysis dict for a single owner.

    Args:
        pensions_list: List of pensions for this owner
        retirement_date: Owner's retirement date or None
        today: Current date
        inflation_rate: Annual inflation percentage (e.g., 2.0 for 2%)

    Returns:
        Dictionary with pension analysis metrics including inflation adjustments
    """
    if not pensions_list:
        return {
            "total_pension": 0.0,
            "predicted_pension": None,
            "annual_withdrawal": 0.0,
            "annual_withdrawal_real": 0.0,
            "monthly_withdrawal": 0.0,
            "monthly_withdrawal_real": 0.0,
            "years_until_depletion": 0,
            "years_until_depletion_inflation": 0,
            "retirement_date": None,
            "years_until_retirement": None,
            "is_sustainable": False,
            "inflation_rate": inflation_rate,
            "pensions": [],
            "predicted_annual_withdrawal": None,
            "predicted_annual_withdrawal_real": None,
            "predicted_monthly_withdrawal": None,
            "predicted_monthly_withdrawal_real": None,
        }

    total_pension = sum(p.pot_value for p in pensions_list)
    annual_withdrawal = total_pension * Decimal("0.06")
    years_until_depletion = _calculate_years_until_depletion(
        total_pension, annual_withdrawal
    )
    years_until_depletion_inflation = _calculate_years_until_depletion_with_inflation(
        total_pension, annual_withdrawal, inflation_rate
    )

    years_until_retirement = None
    predicted_pension_value = None
    predicted_annual_withdrawal = None
    predicted_annual_withdrawal_real = None

    if retirement_date and retirement_date > today:
        years_until_retirement = (retirement_date.year - today.year) + (
            retirement_date.month - today.month
        ) / 12.0
        total_contributions = sum(p.annual_contribution for p in pensions_list)
        predicted_pension_value = _calculate_projected_pension_value(
            total_pension, years_until_retirement, total_contributions
        )
        predicted_annual_withdrawal = predicted_pension_value * Decimal("0.06")
        predicted_annual_withdrawal_real = _calculate_real_purchasing_power(
            predicted_annual_withdrawal, years_until_retirement, inflation_rate
        )

    return {
        "total_pension": float(total_pension),
        "predicted_pension": float(predicted_pension_value)
        if predicted_pension_value
        else None,
        "annual_withdrawal": float(annual_withdrawal),
        "annual_withdrawal_real": float(
            _calculate_real_purchasing_power(annual_withdrawal, 0, inflation_rate)
        ),
        "predicted_annual_withdrawal": float(predicted_annual_withdrawal)
        if predicted_annual_withdrawal
        else None,
        "predicted_annual_withdrawal_real": float(predicted_annual_withdrawal_real)
        if predicted_annual_withdrawal_real
        else None,
        "monthly_withdrawal": float(annual_withdrawal / Decimal("12")),
        "monthly_withdrawal_real": float(
            _calculate_real_purchasing_power(
                annual_withdrawal / Decimal("12"), 0, inflation_rate
            )
        ),
        "predicted_monthly_withdrawal": float(predicted_annual_withdrawal / Decimal("12"))
        if predicted_annual_withdrawal
        else None,
        "predicted_monthly_withdrawal_real": float(
            predicted_annual_withdrawal_real / Decimal("12")
        )
        if predicted_annual_withdrawal_real
        else None,
        "years_until_depletion": years_until_depletion,
        "years_until_depletion_inflation": years_until_depletion_inflation,
        "retirement_date": retirement_date,
        "years_until_retirement": years_until_retirement,
        "is_sustainable": False,
        "inflation_rate": inflation_rate,
        "pensions": [
            {
                "provider": p.provider,
                "pot_value": float(p.pot_value),
                "annual_contribution": float(p.annual_contribution),
                "start_date": p.start_date,
            }
            for p in pensions_list
        ],
    }


def _apply_target_age(analysis: Dict, today: date) -> None:
    """Judge each pot by the age it lasts to if withdrawals start at retirement.

    A withdrawal of 6% of the pot lasts the same number of years whatever its size,
    so the answer depends on the age the withdrawals start.
    """
    target = get_pension_target_age()
    for user in get_all_users():
        data = analysis.get(user.name)
        if not data or not data["total_pension"]:
            continue
        born = user.date_of_birth
        age_now = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        start = max(age_now, user.retirement_age)
        data["age_now"] = age_now
        data["start_age"] = start
        data["lasts_to_age"] = start + data["years_until_depletion_inflation"]
        data["target_age"] = target
        data["is_sustainable"] = data["lasts_to_age"] >= target


def _compute_6percent_rule() -> Dict:
    """Compute 6% pension rule analysis for each owner.

    Returns a dict with per-owner pension analysis including:
    - Current pension balance
    - 6% annual withdrawal amount (nominal and inflation-adjusted)
    - Years until pension depletion (with and without inflation)
    - Years until retirement
    - Sustainability analysis
    """
    pensions = PensionStore().load_all()
    owner_order = get_owner_order()
    retirement_dates = get_owner_retirement_dates()
    inflation_rate = get_inflation_percentage()
    today = date.today()

    # Group pensions by owner
    owner_pensions: Dict[str, List[Pension]] = {owner: [] for owner in owner_order}
    for pension in pensions:
        if pension.owner not in owner_pensions:
            owner_pensions[pension.owner] = []
        owner_pensions[pension.owner].append(pension)

    analysis: Dict[str, Dict] = {}
    for owner in owner_order:
        pensions_list = owner_pensions.get(owner, [])
        retirement_date = retirement_dates.get(owner)
        analysis[owner] = _build_owner_analysis(
            pensions_list, retirement_date, today, inflation_rate
        )

    _apply_target_age(analysis, today)

    return analysis


def _calculate_years_until_depletion(
    initial_balance: Decimal, annual_withdrawal: Decimal
) -> float:
    """Calculate years until pension depletes given 5% annual growth.

    Args:
        initial_balance: Starting pension balance
        annual_withdrawal: Annual 6% withdrawal amount

    Returns:
        Years until balance reaches zero (rounded to 1 decimal)
    """
    if initial_balance <= 0:
        return 0

    balance = float(initial_balance)
    withdrawal = float(annual_withdrawal)
    growth_rate = 0.05
    years = 0

    while balance > 0 and years < 200:  # Max 200 years to prevent infinite loop
        balance = balance * (1 + growth_rate) - withdrawal
        years += 1

    return round(years, 1)


def _calculate_projected_pension_value(
    current_balance: Decimal,
    years_until_retirement: float,
    annual_contributions: Decimal = Decimal("0"),
) -> Decimal:
    """Calculate projected pension value at retirement with 5% annual growth.

    Args:
        current_balance: Current pension balance
        years_until_retirement: Years until retirement date
        annual_contributions: Annual contribution amount (default 0)

    Returns:
        Projected pension value at retirement with 5% compound growth
    """
    if current_balance <= 0 or years_until_retirement <= 0:
        return current_balance

    balance = float(current_balance)
    contrib = float(annual_contributions)
    growth_rate = 1.05
    years = int(years_until_retirement)

    # Compound growth with contributions: (balance + contrib) * 1.05 each year
    for _ in range(years):
        balance = (balance + contrib) * growth_rate

    return Decimal(str(round(balance, 2)))


@reports_bp.route("/reports/6percent-pension-rule")
def pension_6percent_rule() -> str:
    """Display 6% pension rule analysis."""
    analysis = _compute_6percent_rule()
    base_ccy = get_base_currency()
    inflation = get_inflation_percentage()

    return render_template(
        "pension_6percent_rule.html",
        analysis=analysis,
        owner_order=get_owner_order(),
        base_currency=base_ccy,
        inflation_rate=inflation,
    )


def _aggregate_assets_by_symbol(assets: List, base_ccy: str) -> Dict:
    """Aggregate assets by symbol across all platforms with total values.

    Args:
        assets: List of Asset objects
        base_ccy: Base currency for value calculations

    Returns:
        Dict with aggregated holdings keyed by symbol
    """
    aggregated: Dict = {}
    for asset in assets:
        if asset.symbol not in aggregated:
            aggregated[asset.symbol] = {
                "symbol": asset.symbol,
                "description": asset.description,
                "exchange": asset.exchange,
                "shares": Decimal("0"),
                "currency": asset.currency,
                "platforms": set(),
            }
        aggregated[asset.symbol]["shares"] += asset.shares
        aggregated[asset.symbol]["platforms"].add(asset.platform)

    # Calculate current values
    for symbol, holding in aggregated.items():
        price = _get_latest_price(symbol)
        if price:
            fx_rate = fetch_fx_rate(holding["currency"], base_ccy)
            if fx_rate is None:
                fx_rate = Decimal("1")
            total_value = holding["shares"] * price * fx_rate
        else:
            total_value = Decimal("0")

        holding["total_value"] = total_value
        holding["platforms"] = sorted(list(holding["platforms"]))

    return aggregated


def _filter_data_by_owner(selected_owner: str) -> tuple:
    """Filter all data by selected owner or return all if 'Everyone'."""
    all_assets = DataStore().load_all()
    all_cash = CashStore().load_all()
    all_properties = PropertyStore().load_all()
    all_pensions = PensionStore().load_all()

    # Extract RSU assets (type='R')
    all_granted_rsus = [a for a in all_assets if a.asset_type == "R"]

    if selected_owner == "Everyone":
        stocks_list = [a for a in all_assets if a.asset_type == "S"]
        etfs_list = [a for a in all_assets if a.asset_type == "E"]
        return stocks_list, etfs_list, all_cash, all_properties, all_pensions, all_granted_rsus

    stocks_list = [a for a in all_assets if a.asset_type == "S" and a.owner == selected_owner]
    etfs_list = [a for a in all_assets if a.asset_type == "E" and a.owner == selected_owner]
    cash = [c for c in all_cash if c.owner == selected_owner]
    properties = [p for p in all_properties if selected_owner in p.owners]
    pensions = [p for p in all_pensions if p.owner == selected_owner]
    granted_rsus = [r for r in all_granted_rsus if r.owner == selected_owner]
    return stocks_list, etfs_list, cash, properties, pensions, granted_rsus


@reports_bp.route("/reports/financial-advisor-summary")
def financial_advisor_summary() -> str:
    """Display financial advisor summary by owner or for everyone."""
    owner_order = get_owner_order()
    selected_owner = request.args.get("owner", "Everyone")
    base_ccy = get_base_currency()

    # Filter data by selected owner
    stocks_list, etfs_list, cash, properties, pensions, granted_rsus = (
        _filter_data_by_owner(selected_owner)
    )

    # Aggregate by symbol across all platforms with total values
    stocks = _aggregate_assets_by_symbol(stocks_list, base_ccy)
    etfs = _aggregate_assets_by_symbol(etfs_list, base_ccy)

    return render_template(
        "financial_advisor_summary.html",
        breakdown=holdings_breakdown({
            "assets": stocks_list + etfs_list, "cash": cash, "properties": properties,
            "pensions": pensions, "granted_rsus": granted_rsus,
        }, base_ccy, household=selected_owner == "Everyone"),
        owner_order=owner_order,
        selected_owner=selected_owner,
        stocks=stocks,
        etfs=etfs,
        stocks_count=len(stocks_list),
        etfs_count=len(etfs_list),
        cash=cash,
        properties=properties,
        pensions=pensions,
        granted_rsus=granted_rsus,
        base_currency=base_ccy,
    )


def _compute_etf_holdings_by_owner(  # pylint: disable=too-many-locals
    etfs: List, asset_values: Dict, base_ccy: str, deemed_disposal_tax_pct: float
) -> Dict[str, List[Dict]]:
    """Compute ETF holdings by owner for deemed disposal report.

    Deemed disposal required only for ETFs held > 7.5 years with positive gains.

    Args:
        etfs: List of ETF assets
        asset_values: Dict mapping symbol to (current_value, pl) tuples
        base_ccy: Base currency for FX conversion
        deemed_disposal_tax_pct: Tax percentage for deemed disposal calculation

    Returns:
        Dict mapping owner to list of holding summaries with tax calculations
    """
    holdings_by_owner: Dict[str, Dict] = {}

    for pos, etf in enumerate(etfs):
        if etf.owner not in holdings_by_owner:
            holdings_by_owner[etf.owner] = {}

        fx_rate = fetch_fx_rate(etf.currency, base_ccy) or Decimal("1")
        cost = etf.shares * etf.purchase_price * fx_rate
        current_val, pl = asset_values.get(pos, (None, None))

        key = (etf.platform, etf.symbol)
        if key not in holdings_by_owner[etf.owner]:
            holdings_by_owner[etf.owner][key] = {
                "institution": etf.platform,
                "symbol": etf.symbol,
                "total_shares": Decimal("0"),
                "cost_basis": Decimal("0"),
                "market_value": Decimal("0"),
                "pl": Decimal("0"),
                "earliest_date": etf.date,
            }
        else:
            # Track earliest purchase date
            if etf.date < holdings_by_owner[etf.owner][key]["earliest_date"]:
                holdings_by_owner[etf.owner][key]["earliest_date"] = etf.date

        holdings_by_owner[etf.owner][key]["total_shares"] += etf.shares
        holdings_by_owner[etf.owner][key]["cost_basis"] += cost
        if current_val is not None:
            holdings_by_owner[etf.owner][key]["market_value"] += current_val
            if pl is not None:
                holdings_by_owner[etf.owner][key]["pl"] += pl
        else:
            holdings_by_owner[etf.owner][key]["market_value"] += cost

    # Convert to list and compute derived metrics
    result = {}
    today = date.today()
    for owner, holdings in holdings_by_owner.items():
        result[owner] = []
        for holding in holdings.values():
            total_shares = holding["total_shares"]
            avg_price = (holding["cost_basis"] / total_shares
                         if total_shares > 0 else Decimal("0"))
            unrealized_pl = holding["pl"]

            # Calculate holding period in years
            earliest_date = holding["earliest_date"]
            holding_years = (today - earliest_date).days / 365.25

            # Deemed disposal required only if held > 7.5 years AND has positive gains
            deemed_disposal_required = holding_years > 7.5 and unrealized_pl > 0
            tax_amount = (unrealized_pl * Decimal(str(deemed_disposal_tax_pct)) / Decimal("100")
                         if deemed_disposal_required else Decimal("0"))

            # Calculate when deemed disposal will be due (7.5 years from purchase)
            deemed_disposal_due_date = earliest_date + timedelta(days=int(7.5 * 365.25))

            result[owner].append({
                "institution": holding["institution"],
                "symbol": holding["symbol"],
                "total_shares": total_shares,
                "cost_basis": holding["cost_basis"],
                "market_value": holding["market_value"],
                "avg_price": avg_price,
                "unrealized_pl": unrealized_pl,
                "deemed_disposal_required": "Yes" if deemed_disposal_required else "No",
                "tax_amount": tax_amount,
                "deemed_disposal_due_date": deemed_disposal_due_date,
            })

        # Sort by symbol
        result[owner].sort(key=lambda x: x["symbol"])

    return result


def _get_etf_asset_values(etfs: List, base_ccy: str) -> Dict[int, tuple]:
    """Compute current values and P&L for ETF assets."""
    asset_values: Dict[int, tuple] = {}
    for idx, etf in enumerate(etfs):
        latest_price = _get_latest_price(etf.symbol)
        if latest_price is None:
            asset_values[idx] = (None, None)
        else:
            fx_rate = fetch_fx_rate(etf.currency, base_ccy) or Decimal("1")
            current_value = etf.shares * latest_price * fx_rate
            cost_basis = etf.shares * etf.purchase_price * fx_rate
            pl = current_value - cost_basis
            asset_values[idx] = (current_value, pl)
    return asset_values


@reports_bp.route("/reports/deemed-disposal")
def deemed_disposal() -> str:
    """Display deemed disposal tax report for ETFs, optionally filtered by owner."""
    owner_order = get_owner_order()
    base_ccy = get_base_currency()
    deemed_disposal_tax_pct = get_deemed_disposal_tax_percentage()
    selected_owner = request.args.get("owner", "Everyone")

    # Load all ETFs
    all_assets = DataStore().load_all()
    etfs = [a for a in all_assets if a.asset_type == "E"]

    # Filter ETFs by selected owner if not "Everyone"
    if selected_owner != "Everyone":
        etfs = [e for e in etfs if e.owner == selected_owner]

    # Compute asset values
    asset_values = _get_etf_asset_values(etfs, base_ccy)

    # Compute holdings by owner
    holdings_by_owner = _compute_etf_holdings_by_owner(
        etfs, asset_values, base_ccy, deemed_disposal_tax_pct
    )

    # Calculate totals per owner
    owner_totals = {}
    for owner in owner_order:
        if owner not in holdings_by_owner:
            holdings_by_owner[owner] = []
        owner_holdings = holdings_by_owner[owner]
        owner_totals[owner] = {
            "cost_basis": sum(h["cost_basis"] for h in owner_holdings),
            "market_value": sum(h["market_value"] for h in owner_holdings),
            "unrealized_pl": sum(h["unrealized_pl"] for h in owner_holdings),
            "total_tax": sum(h["tax_amount"] for h in owner_holdings),
        }

    # Separate holdings by tax status (due now vs. upcoming)
    all_holdings = []
    for owner_holdings in holdings_by_owner.values():
        all_holdings.extend(owner_holdings)

    due_now = [h for h in all_holdings if h["deemed_disposal_required"] == "Yes"]
    upcoming = [h for h in all_holdings if h["deemed_disposal_required"] == "No"]

    # Calculate portfolio-wide totals
    portfolio_totals = {
        "total_holdings": len(all_holdings),
        "total_cost_basis": sum(h["cost_basis"] for h in all_holdings),
        "total_market_value": sum(h["market_value"] for h in all_holdings),
        "total_tax_due": sum(h["tax_amount"] for h in all_holdings),
        "due_now_count": len(due_now),
        "due_now_tax": sum(h["tax_amount"] for h in due_now),
        "upcoming_count": len(upcoming),
        "upcoming_tax": sum(h["tax_amount"] for h in upcoming),
    }

    return render_template(
        "deemed_disposal.html",
        owner_order=owner_order,
        holdings_by_owner=holdings_by_owner,
        owner_totals=owner_totals,
        base_ccy=base_ccy,
        deemed_disposal_tax_percentage=deemed_disposal_tax_pct,
        selected_owner=selected_owner,
        due_now=due_now,
        upcoming=upcoming,
        portfolio_totals=portfolio_totals,
    )


def _get_year_end_price(symbol: str, year: int) -> Optional[Decimal]:
    """Get the year-end (Dec 31) closing price for a symbol in a given year.

    Args:
        symbol: Stock/ETF symbol
        year: Year (e.g., 2021)

    Returns:
        Price as Decimal, or None if not available
    """
    try:
        # Access the price cache singleton to get monthly data
        instance = PriceCache.get_instance()
        instance._ensure_loaded()  # pylint: disable=protected-access
        if symbol not in instance._monthly_cache:  # pylint: disable=protected-access
            return None
        year_end_key = f"{year}-12-31"
        months = instance._monthly_cache[symbol].get("months", {})  # pylint: disable=protected-access
        if year_end_key in months:
            return Decimal(str(months[year_end_key]))
    except (KeyError, ValueError):
        pass
    return None


def _get_price_for_item(item) -> Optional[Decimal]:
    """Get purchase/grant price from item, handling both Assets and RSUs."""
    if hasattr(item, 'purchase_price'):
        return item.purchase_price
    if hasattr(item, 'grant_price'):
        return item.grant_price
    return None


def _currency_symbol(ccy_code: str) -> str:
    """Convert currency code to symbol."""
    symbols = {"EUR": "€", "USD": "$", "GBP": "£"}
    return symbols.get(ccy_code, ccy_code)


def _get_fx_rate(currency: str, base_ccy: str) -> Decimal:
    """Get FX rate for currency conversion, defaulting to 1 on error."""
    if currency == base_ccy:
        return Decimal("1")
    try:
        return Decimal(str(fetch_fx_rate(currency, base_ccy)))
    except ValueError:
        return Decimal("1")


def _calc_closing_balance_for_year(holdings: List, year: int,
                                    base_ccy: str) -> Decimal:
    """Calculate total portfolio value at year-end using year-end prices.

    For current year, uses latest available price (daily cache).
    For past years, uses December 31 closing price.
    """
    closing_balance = Decimal("0")
    current_year = datetime.utcnow().year

    for item in holdings:
        # For current year, use latest price; for past years, use year-end
        if year == current_year:
            year_end_price = _get_latest_price(item.symbol)
        else:
            year_end_price = _get_year_end_price(item.symbol, year)

        if year_end_price is None:
            year_end_price = _get_price_for_item(item)
        if year_end_price is None:
            continue

        fx_rate = _get_fx_rate(item.currency, base_ccy)
        closing_balance += item.shares * year_end_price * fx_rate
    return closing_balance


def _build_yearly_holdings_and_purchases(items: List, base_ccy: str) \
        -> Tuple[Dict, Dict, int, int]:
    """Build yearly holdings and purchases tracking.

    Returns:
        Tuple of (yearly_holdings, yearly_purchases, first_year, current_year)
    """
    yearly_holdings = {}
    yearly_purchases = {}
    dates = []

    for item in items:
        item_date = item.date if hasattr(item, 'date') else item.grant_date
        dates.append(item_date)
        purchase_year = item_date.year
        purchase_price = _get_price_for_item(item)

        if purchase_price is None:
            continue

        fx_rate = _get_fx_rate(item.currency, base_ccy)
        cost = item.shares * purchase_price * fx_rate

        if purchase_year not in yearly_purchases:
            yearly_purchases[purchase_year] = Decimal("0")
        yearly_purchases[purchase_year] += cost

        # Track holdings for all years from purchase onwards
        current_year = datetime.utcnow().year
        for year in range(purchase_year, current_year + 1):
            if year not in yearly_holdings:
                yearly_holdings[year] = []
            yearly_holdings[year].append(item)

    first_year = min(d.year for d in dates) if dates else 0
    current_year = datetime.utcnow().year
    return yearly_holdings, yearly_purchases, first_year, current_year


def _aggregate_yoy_by_asset_type(items: List, base_ccy: str) -> List[Dict]:
    """Build year-by-year waterfall: opening → purchases → growth → closing.

    Uses year-end prices to calculate actual portfolio growth each year,
    including years with no new purchases.

    Args:
        items: List of Asset/GrantedRSU/FutureRSU objects
        base_ccy: Base currency for FX conversion

    Returns:
        List of dicts with year, opening_balance, purchases, growth, closing_balance
    """
    if not items:
        return []

    yearly_holdings, yearly_purchases, first_year, current_year = \
        _build_yearly_holdings_and_purchases(items, base_ccy)

    if first_year == 0:
        return []

    # Build waterfall
    result = []
    running_balance = Decimal("0")

    for year in range(first_year, current_year + 1):
        holdings_this_year = yearly_holdings.get(year, [])
        purchases = yearly_purchases.get(year, Decimal("0"))
        closing_balance = _calc_closing_balance_for_year(holdings_this_year, year,
                                                          base_ccy)
        growth = closing_balance - running_balance - purchases

        # Only show years with activity
        if running_balance > 0 or purchases > 0 or closing_balance > 0:
            result.append({
                "year": year,
                "opening_balance": running_balance,
                "purchases": purchases,
                "growth": growth,
                "closing_balance": closing_balance,
                "has_loss": growth < 0,
            })

        running_balance = closing_balance

    return result


def _compute_yoy_investment_growth() -> Dict:
    """Compute year-over-year investment growth by owner and asset type."""
    owner_order = get_owner_order()
    base_ccy = get_base_currency()

    # Group items by owner and asset type
    owner_data = {}  # {owner: {asset_type: [items]}}

    # Process stocks and ETFs
    all_assets = DataStore().load_all()
    for asset in all_assets:
        owner = asset.owner
        if owner not in owner_data:
            owner_data[owner] = {}

        if asset.asset_type == "R":
            continue  # vested RSUs have their own group below
        asset_type_key = "Stocks" if asset.asset_type == "S" else "ETFs"
        if asset_type_key not in owner_data[owner]:
            owner_data[owner][asset_type_key] = []

        owner_data[owner][asset_type_key].append(asset)

    # Process granted RSUs (assets with type='R')
    all_assets = DataStore().load_all()
    all_rsus = [a for a in all_assets if a.asset_type == "R"]
    for rsu in all_rsus:
        owner = rsu.owner
        if owner not in owner_data:
            owner_data[owner] = {}

        if "Granted RSUs" not in owner_data[owner]:
            owner_data[owner]["Granted RSUs"] = []

        owner_data[owner]["Granted RSUs"].append(rsu)

    # Aggregate by year within each asset type
    aggregated_data = {}
    for owner in owner_order:
        aggregated_data[owner] = {}
        owner_items = owner_data.get(owner, {})
        for asset_type in ["Stocks", "ETFs", "Granted RSUs"]:
            items = owner_items.get(asset_type, [])
            aggregated_data[owner][asset_type] = _aggregate_yoy_by_asset_type(
                items, base_ccy
            )

    aggregated_data["Everyone"] = {
        asset_type: _aggregate_yoy_by_asset_type(
            [item for owner in owner_order
             for item in owner_data.get(owner, {}).get(asset_type, [])],
            base_ccy,
        )
        for asset_type in ["Stocks", "ETFs", "Granted RSUs"]
    }

    return aggregated_data


def _find_best_and_worst_performers(items: List, year: int,  # pylint: disable=too-many-locals
                                     base_ccy: str) -> Tuple[Optional[str], Optional[str]]:
    """Find best and worst performing holdings in a year.

    For current year, uses latest available price (daily cache).
    For past years, uses December 31 closing price.
    """
    best_item, best_gain = None, Decimal("0")
    worst_item, worst_loss = None, Decimal("0")
    current_year = datetime.utcnow().year

    for item in items:
        item_date = item.date if hasattr(item, 'date') else item.grant_date
        if item_date.year > year:
            continue

        # For current year, use latest price; for past years, use year-end
        if year == current_year:
            year_end = _get_latest_price(item.symbol)
        else:
            year_end = _get_year_end_price(item.symbol, year)
        year_end = year_end or _get_price_for_item(item)
        if year_end is None:
            continue

        year_start = _get_year_end_price(item.symbol, year - 1)
        if year_start is None:
            year_start = _get_price_for_item(item) if item_date.year == year else None
        if year_start is None:
            continue

        change = item.shares * (year_end - year_start) * _get_fx_rate(item.currency, base_ccy)

        if change > best_gain:
            best_gain, best_item = change, item
        if -change > worst_loss:
            worst_loss, worst_item = -change, item

    best_str = None
    worst_str = None
    ccy_sym = _currency_symbol(base_ccy)
    if best_item and best_gain > 0:
        best_str = f"Best performer: {best_item.symbol} gained {ccy_sym}{best_gain:,.0f}"
    if worst_item and worst_loss > 0:
        worst_str = f"Worst performer: {worst_item.symbol} dropped {ccy_sym}{worst_loss:,.0f}"
    return best_str, worst_str


def _calc_year_insights(year_data: Dict, year: int, items: List,  # pylint: disable=too-many-branches,too-many-locals
                        base_ccy: str) -> List[str]:
    """Generate up to 6 key insights for a year's performance.

    Args:
        year_data: Dict with opening_balance, purchases, growth, closing_balance
        year: Year to analyze
        items: List of all holdings (to find worst performer)
        base_ccy: Base currency for formatting

    Returns:
        List of insight strings
    """
    insights = []
    opening = year_data["opening_balance"]
    purchases = year_data["purchases"]
    growth = year_data["growth"]
    closing = year_data["closing_balance"]
    ccy_sym = _currency_symbol(base_ccy)

    # Insight 1: Opening balance and purchases
    if opening > 0 and purchases > 0:
        insights.append(
            f"Started with {ccy_sym}{opening:,.0f}, added {ccy_sym}{purchases:,.0f}"
        )
    elif opening > 0:
        insights.append(f"Carried forward {ccy_sym}{opening:,.0f} from prior year")
    elif purchases > 0:
        insights.append(f"First investments: {ccy_sym}{purchases:,.0f}")

    # Insight 2: Growth performance
    if closing > 0:
        pct_growth = (growth / (opening + purchases)) * 100 if (opening + purchases) > 0 else 0
        if growth > 0:
            insights.append(f"Portfolio grew {pct_growth:+.1f}% ({ccy_sym}{growth:,.0f})")
        elif growth < 0:
            insights.append(f"Portfolio declined {pct_growth:.1f}% ({ccy_sym}{growth:,.0f})")
        else:
            insights.append("No market movement this year")

    # Insight 3: Find best and worst performers
    if items:
        best, worst = _find_best_and_worst_performers(items, year, base_ccy)
        if best:
            insights.append(best)
        if worst:
            insights.append(worst)

    # Insight 5: Closing balance and status
    if closing > 0:
        current_year = datetime.utcnow().year
        label = "YTD" if year == current_year else "Ended year"
        change = ((closing - opening) / opening * 100) if opening > 0 else 0
        if change >= 0:
            insights.append(f"{label} with {ccy_sym}{closing:,.0f} (+{change:.1f}%)")
        else:
            insights.append(f"{label} with {ccy_sym}{closing:,.0f} ({change:.1f}%)")

    return insights[:6]  # Return max 6 insights


@reports_bp.route("/reports/yoy-investment-growth")
def yoy_investment_growth() -> str:  # pylint: disable=too-many-locals
    """Display year-over-year investment growth report as waterfall chart."""
    owner_order = get_owner_order()
    selected_owner = request.args.get("owner") or "Everyone"
    base_ccy = get_base_currency()

    # Get YoY data for all owners
    yoy_data = _compute_yoy_investment_growth()

    # Load owner's items for worst-performer analysis
    all_assets = DataStore().load_all()
    owner_assets = [a for a in all_assets if selected_owner in ("Everyone", a.owner)]
    owner_rsus = [r for r in owner_assets if r.asset_type == "R"]

    # Get data for selected owner and convert Decimals to floats
    selected_data = {}
    raw_data = yoy_data.get(selected_owner, {})
    for asset_type, items in raw_data.items():
        # Get correct items list for this asset type
        if asset_type == "Stocks":
            type_items = [a for a in owner_assets if a.asset_type == "S"]
        elif asset_type == "ETFs":
            type_items = [a for a in owner_assets if a.asset_type == "E"]
        else:  # Granted RSUs
            type_items = owner_rsus

        selected_data[asset_type] = [
            {
                "year": item["year"],
                "opening_balance": float(item["opening_balance"]),
                "purchases": float(item["purchases"]),
                "growth": float(item["growth"]),
                "closing_balance": float(item["closing_balance"]),
                "has_loss": item["has_loss"],
                "insights": _calc_year_insights(item, item["year"], type_items,
                                               base_ccy),
            }
            for item in items
        ]

    return render_template(
        "yoy_investment_growth.html",
        owner_order=owner_order,
        selected_owner=selected_owner,
        selected_data=selected_data,
        base_ccy=base_ccy,
    )


def create_blueprint():
    """Create and return the reports blueprint for registration."""
    return reports_bp
