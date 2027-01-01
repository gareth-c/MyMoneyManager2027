"""Dashboard metrics and analysis calculations for financial insights."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from mymoney.fx_rate_cache import rate_for_request


def calculate_retirement_readiness(owner_order) -> List[Dict[str, Any]]:
    """Calculate retirement readiness gauge for each owner (from 6% pension rule).

    Returns:
        List of {owner, status, color, pct_filled, years_until_depletion, years_until_retirement}
    """
    from web.routes.reports import _compute_6percent_rule  # pylint: disable=import-outside-toplevel

    readiness_list = []
    analysis = _compute_6percent_rule()

    for owner in owner_order:
        if owner not in analysis:
            continue

        owner_analysis = analysis[owner]
        years_until_depletion = owner_analysis.get("years_until_depletion_inflation", 0)
        years_until_retirement = owner_analysis.get("years_until_retirement")

        if years_until_retirement is None:
            status = "Not Set"
            color = "gray"
            pct_filled = 0
        elif years_until_depletion > years_until_retirement:
            status = "✓ Sustainable"
            color = "green"
            pct_filled = min(100, (years_until_depletion / years_until_retirement) * 100)
        elif years_until_depletion > years_until_retirement * 0.8:
            status = "⚠ At Risk"
            color = "orange"
            pct_filled = (years_until_depletion / years_until_retirement) * 100
        else:
            status = "❌ Critical"
            color = "red"
            pct_filled = (years_until_depletion / years_until_retirement) * 100

        readiness_list.append({
            "owner": owner,
            "status": status,
            "color": color,
            "pct_filled": round(pct_filled, 1),
            "years_until_depletion": round(years_until_depletion, 1),
            "years_until_retirement": years_until_retirement,
        })

    return readiness_list


# pylint: disable=too-many-locals,too-many-branches,too-many-statements
def calculate_confidence_score(net_worth_data: Dict[str, Dict[str, Decimal]],
                               data_sources: dict,
                               base_ccy: str,
                               owner_order) -> Dict[str, Any]:
    """Calculate overall financial confidence score (0-100).

    Score factors:
    - Pension sustainability (20 pts)
    - Cash reserves (20 pts)
    - Emergency fund (20 pts)
    - Portfolio diversity (20 pts)
    - Retirement trajectory (20 pts)

    Returns:
        Dict with {score, breakdown: {factor: points}}
    """
    from web.routes.reports import _compute_6percent_rule  # pylint: disable=import-outside-toplevel

    score = 0
    breakdown = {}
    fx_cache: Dict[str, Decimal] = {}

    # Factor 1: Pension sustainability (20 pts)
    analysis = _compute_6percent_rule()
    pension_pts = 0
    sustainable_count = 0
    for owner in owner_order:
        if owner in analysis:
            owner_analysis = analysis[owner]
            if owner_analysis.get("is_sustainable"):
                sustainable_count += 1
    if owner_order:
        pension_pts = (sustainable_count / len(owner_order)) * 20
    breakdown["Pension Sustainability"] = round(pension_pts, 1)
    score += pension_pts

    # Factor 2: Cash reserves (20 pts)
    total_cash = Decimal("0")
    total_nw = sum(Decimal(str(nwd.get("total", 0))) for nwd in net_worth_data.values())
    for account in data_sources.get("cash", []):
        fx = rate_for_request(account.currency, base_ccy, fx_cache)
        total_cash += account.balance * fx

    cash_ratio = (total_cash / total_nw * 100) if total_nw > 0 else 0
    if cash_ratio > 10:
        cash_pts = 20
    elif cash_ratio > 5:
        cash_pts = 10
    else:
        cash_pts = 0
    breakdown["Cash Reserves"] = round(cash_pts, 1)
    score += cash_pts

    # Factor 3: Emergency fund (20 pts) - simplified as 6 months of expenses estimate
    # Assume monthly expenses = 5% of portfolio value
    monthly_expenses = float(total_nw / 100 * 5 / 12)
    six_month_fund = monthly_expenses * 6
    if total_cash > Decimal(str(six_month_fund)):
        emergency_pts = 20
    elif total_cash > Decimal(str(six_month_fund / 2)):
        emergency_pts = 10
    else:
        emergency_pts = 0
    breakdown["Emergency Fund"] = round(emergency_pts, 1)
    score += emergency_pts

    # Factor 4: Portfolio diversity (20 pts)
    asset_types = set()
    if data_sources.get("assets"):
        asset_types.add("Investments")
    if data_sources.get("cash"):
        asset_types.add("Cash")
    if data_sources.get("pensions"):
        asset_types.add("Pensions")
    if data_sources.get("properties"):
        asset_types.add("Properties")
    if data_sources.get("granted_rsus"):
        asset_types.add("RSUs")

    diversity_pts = min(20, len(asset_types) * 4)  # Max 20 pts at 5+ types
    breakdown["Diversity"] = round(diversity_pts, 1)
    score += diversity_pts

    # Factor 5: Retirement trajectory (20 pts)
    retirement_pts = 0
    on_track_count = 0
    for owner in owner_order:
        if owner in analysis:
            owner_analysis = analysis[owner]
            if owner_analysis.get("is_sustainable"):
                on_track_count += 1
    if owner_order:
        retirement_pts = (on_track_count / len(owner_order)) * 20
    breakdown["Retirement Track"] = round(retirement_pts, 1)
    score += retirement_pts

    return {
        "score": round(score, 0),
        "breakdown": breakdown,
        "max_score": 100,
    }


def calculate_wealth_velocity(snapshots: List[Dict[str, Any]],
                              current_nw: Dict[str, Decimal]) -> Dict[str, Any]:
    """Calculate wealth velocity (daily/weekly growth rate and projection).

    Returns:
        Dict with {daily_growth, weekly_growth, direction, years_to_million}
    """
    if not snapshots or len(snapshots) < 2:
        return {
            "daily_growth": 0.0,
            "weekly_growth": 0.0,
            "direction": "→",
            "years_to_million": None,
        }

    current_total = sum(Decimal(str(v.get("total", 0))) for v in current_nw.values())
    now = datetime.now()

    # Find 7-day and 30-day snapshots
    nw_7d_ago: Optional[Decimal] = None
    nw_30d_ago: Optional[Decimal] = None

    for snapshot in reversed(snapshots):
        snap_time = datetime.fromisoformat(snapshot["timestamp"])
        age_days = (now - snap_time).days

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

    # Calculate growth rates
    daily_growth = float(Decimal("0"))
    weekly_growth = float(Decimal("0"))

    if nw_7d_ago and nw_7d_ago > 0:
        daily_growth = float((current_total - nw_7d_ago) / 7)
    if nw_30d_ago and nw_30d_ago > 0:
        weekly_growth = float((current_total - nw_30d_ago) / 4.3)

    # Determine direction
    if daily_growth > (weekly_growth / 7 if weekly_growth else 0) * 1.2:
        direction = "↗"
    elif daily_growth < (weekly_growth / 7 if weekly_growth else 0) * 0.8:
        direction = "↘"
    else:
        direction = "→"

    # Calculate years to €1M
    years_to_million = None
    if daily_growth > 0:
        remaining = float(Decimal("1000000") - current_total)
        if remaining > 0:
            years_to_million = remaining / (daily_growth * 365)

    return {
        "daily_growth": round(daily_growth, 2),
        "weekly_growth": round(weekly_growth, 2),
        "direction": direction,
        "years_to_million": round(years_to_million, 1) if years_to_million else None,
    }


# pylint: disable=too-many-branches
def calculate_achievement_badges(net_worth_data: Dict[str, Dict[str, Decimal]],
                                 data_sources: dict,
                                 base_ccy: str) -> List[Dict[str, Any]]:
    """Calculate achievement badges based on portfolio milestones.

    Returns:
        List of {emoji, title, unlocked, unlock_date, progress_text}
    """
    badges = []
    current_total = sum(Decimal(str(v.get("total", 0))) for v in net_worth_data.values())
    total_cash = Decimal("0")
    fx_cache: Dict[str, Decimal] = {}

    for account in data_sources.get("cash", []):
        fx = rate_for_request(account.currency, base_ccy, fx_cache)
        total_cash += account.balance * fx

    # Badge 1: Millionaire Club
    if current_total >= Decimal("1000000"):
        badges.append({
            "emoji": "💰",
            "title": "Millionaire Club",
            "unlocked": True,
            "unlock_date": datetime.now().strftime("%Y-%m-%d"),
            "progress_text": None,
        })
    else:
        badges.append({
            "emoji": "💰",
            "title": "Millionaire Club",
            "unlocked": False,
            "unlock_date": None,
            "progress_text": f"€{float(current_total):,.0f} of €1,000,000",
        })

    # Badge 2: Five Million
    if current_total >= Decimal("5000000"):
        badges.append({
            "emoji": "🎯",
            "title": "Five Million",
            "unlocked": True,
            "unlock_date": datetime.now().strftime("%Y-%m-%d"),
            "progress_text": None,
        })
    else:
        badges.append({
            "emoji": "🎯",
            "title": "Five Million",
            "unlocked": False,
            "unlock_date": None,
            "progress_text": f"€{float(current_total):,.0f} of €5,000,000",
        })

    # Badge 3: Emergency Fund Hero (6 months of expenses)
    monthly_expenses = float(current_total / 100 * 5 / 12)
    six_month_fund = monthly_expenses * 6
    if total_cash >= Decimal(str(six_month_fund)):
        badges.append({
            "emoji": "🛡️",
            "title": "Emergency Fund Hero",
            "unlocked": True,
            "unlock_date": datetime.now().strftime("%Y-%m-%d"),
            "progress_text": None,
        })
    else:
        badges.append({
            "emoji": "🛡️",
            "title": "Emergency Fund Hero",
            "unlocked": False,
            "unlock_date": None,
            "progress_text": f"€{float(total_cash):,.0f} of €{six_month_fund:,.0f}",
        })

    # Badge 4: Portfolio Diversified
    asset_types = 0
    if data_sources.get("assets"):
        asset_types += 1
    if data_sources.get("cash"):
        asset_types += 1
    if data_sources.get("pensions"):
        asset_types += 1
    if data_sources.get("properties"):
        asset_types += 1
    if data_sources.get("granted_rsus"):
        asset_types += 1

    if asset_types >= 5:
        badges.append({
            "emoji": "📈",
            "title": "Fully Diversified",
            "unlocked": True,
            "unlock_date": datetime.now().strftime("%Y-%m-%d"),
            "progress_text": None,
        })
    else:
        badges.append({
            "emoji": "📈",
            "title": "Fully Diversified",
            "unlocked": False,
            "unlock_date": None,
            "progress_text": f"{asset_types} of 5 asset types",
        })

    return badges
