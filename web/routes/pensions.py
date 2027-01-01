"""Flask routes for pension management."""

import sqlite3
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from flask import Blueprint, flash, redirect, render_template, request, url_for

from mymoney import optional_fields
from mymoney.optional_fields import PENSION_FIELDS
from mymoney.app_config import get_base_currency, get_owner_order, get_owner_retirement_dates
from mymoney.pension_model import Pension
from mymoney.pension_store import PensionStore
from mymoney.price_fetcher import fetch_fx_rate

pensions_bp = Blueprint("pensions", __name__)


def _form_context() -> dict:
    """Get context data for pension forms."""
    return {"owners": get_owner_order()}


def _convert_pension_to_base_currency(
    pension: Pension, base_ccy: str
) -> Dict[str, Any]:
    """Convert pension pot value and contribution to base currency.

    Args:
        pension: Pension object with original currency values
        base_ccy: Base currency to convert to

    Returns:
        Dict with converted pot_value and annual_contribution, original currency,
        and an 'fx_rate_applied' flag.
    """
    # If already in base currency, return as-is
    if pension.currency == base_ccy:
        return {
            "pot_value": pension.pot_value,
            "annual_contribution": pension.annual_contribution,
            "fx_rate_applied": False,
        }

    # Fetch FX rate and convert
    fx_rate = fetch_fx_rate(pension.currency, base_ccy)
    if fx_rate is None:
        # Fallback: return original values if FX rate unavailable
        return {
            "pot_value": pension.pot_value,
            "annual_contribution": pension.annual_contribution,
            "fx_rate_applied": False,
        }

    converted_pot = pension.pot_value * Decimal(str(fx_rate))
    converted_contrib = pension.annual_contribution * Decimal(str(fx_rate))

    return {
        "pot_value": converted_pot,
        "annual_contribution": converted_contrib,
        "fx_rate_applied": True,
    }


def _project_pension_growth(
    current_pot: Decimal,
    annual_contrib: Decimal,
    years_to_retire: int,
    annual_return: float = 0.05,
) -> List[Decimal]:
    """Project pension growth with compound annual return.

    Formula: pot[year+1] = (pot[year] + annual_contrib) × (1 + annual_return)

    Args:
        current_pot: Current pension pot value
        annual_contrib: Annual contribution amount
        years_to_retire: Number of years until retirement
        annual_return: Expected annual return rate (default 5%)

    Returns:
        List of projected pot values for each year (0 to years_to_retire)
    """
    projections = [current_pot]
    for _ in range(years_to_retire):
        next_pot = (projections[-1] + annual_contrib) * Decimal(1 + annual_return)
        projections.append(next_pot)
    return projections


def _pensions_today(owner_groups: Dict[str, List[tuple]]) -> Dict[str, Decimal]:
    """What the shown pots hold now, and a year on with payments and assumed growth."""
    rows = [converted for group in owner_groups.values() for _, _, converted in group]
    today = sum((row["pot_value"] for row in rows), Decimal("0"))
    paid = sum((row["annual_contribution"] for row in rows), Decimal("0"))
    in_a_year = _project_pension_growth(today, paid, 1)[1]
    return {"value": today, "paid": paid, "growth": in_a_year - today - paid,
            "in_a_year": in_a_year}


def _compute_year_breakdown(
    pension: Pension,
    projections: List[Decimal],
    years_to_retire: int,
) -> List[Dict[str, Any]]:
    """Compute year-by-year breakdown for display.

    Args:
        pension: Pension object
        projections: List of projected pot values
        years_to_retire: Number of years until retirement

    Returns:
        List of dicts with year, contributions paid, pot value, and growth
    """
    breakdown = []
    for year in range(years_to_retire + 1):
        total_contributions = pension.annual_contribution * Decimal(year)
        pot_value = projections[year]
        growth = pot_value - pension.pot_value - total_contributions

        breakdown.append({
            "year": year,
            "contributions": float(total_contributions),
            "pot_value": float(pot_value),
            "growth": float(growth),
        })

    return breakdown


def _pension_from_form() -> Optional[Pension]:
    """Parse and validate pension form data.

    Returns:
        Pension object if valid, None if validation fails.
    """
    try:
        provider = request.form.get("provider", "").strip()
        owner = request.form.get("owner", "").strip()
        pot_value = Decimal(request.form.get("pot_value", "0"))
        currency = request.form.get("currency", "EUR").upper()
        start_date = date.fromisoformat(request.form.get("start_date", date.today().isoformat()))
        annual_contribution = Decimal(
            request.form.get("annual_contribution", "0")
        )
        notes = request.form.get("notes", "").strip()

        return Pension(
            provider=provider,
            owner=owner,
            pot_value=pot_value,
            currency=currency,
            start_date=start_date,
            annual_contribution=annual_contribution,
            notes=notes,
            **optional_fields.load(PENSION_FIELDS, request.form),
        )
    except (ValueError, TypeError, KeyError) as e:
        flash(f"Invalid pension data: {str(e)}", "error")
        return None


@pensions_bp.route("/pensions")
def index() -> str:  # pylint: disable=too-many-locals
    """Display all pensions, grouped by owner with optional owner filter."""
    pensions = PensionStore().load_all()
    base_ccy = get_base_currency()
    owner_order = get_owner_order()
    selected_owner = request.args.get("owner", "Everyone")

    # Group by owner, preserving global index
    # owner_groups maps owner -> list of (global_idx, pension, converted) tuples
    owner_groups: Dict[str, List[tuple]] = {}
    for idx, pension in enumerate(pensions):
        if pension.owner not in owner_groups:
            owner_groups[pension.owner] = []
        converted = _convert_pension_to_base_currency(pension, base_ccy)
        owner_groups[pension.owner].append((idx, pension, converted))

    # Filter by selected owner if not "Everyone"
    if selected_owner != "Everyone":
        filtered_groups: Dict[str, List[tuple]] = {}
        if selected_owner in owner_groups:
            filtered_groups[selected_owner] = owner_groups[selected_owner]
        owner_groups = filtered_groups

    # Order by configured owner list, then include any dynamic owners
    ordered_groups: Dict[str, List[tuple]] = {}
    all_owners = sorted(set(owner_order) | set(owner_groups.keys()))
    for owner in all_owners:
        if owner in owner_groups:
            ordered_groups[owner] = owner_groups[owner]

    # Calculate owner summaries (total pot and contributions)
    owner_summaries: Dict[str, Dict[str, float]] = {}
    for owner, pensions_list in ordered_groups.items():
        total_pot = Decimal("0")
        total_contributions = Decimal("0")
        for _, _, converted in pensions_list:
            total_pot += Decimal(str(converted["pot_value"]))
            if converted.get("annual_contribution"):
                total_contributions += Decimal(str(converted["annual_contribution"]))
        owner_summaries[owner] = {
            "total_pot": float(total_pot),
            "total_contributions": float(total_contributions),
        }

    return render_template(
        "pensions.html",
        owner_groups=ordered_groups,
        owner_summaries=owner_summaries,
        today=_pensions_today(ordered_groups),
        base_ccy=base_ccy,
        owner_order=all_owners,
        selected_owner=selected_owner,
    )


@pensions_bp.route("/pensions/add", methods=["GET", "POST"])
def add() -> str:
    """Display form to add new pension or save submitted form."""
    if request.method == "POST":
        pension = _pension_from_form()
        if pension is None:
            return render_template("pension_form.html", **_form_context())

        try:
            PensionStore().upsert(pension)
            flash(
                f"Pension '{pension.provider}' for {pension.owner} added successfully.",
                "success",
            )
            return redirect(url_for("pensions.index"))
        except (ValueError, OSError, sqlite3.Error) as e:
            flash(f"Error saving pension: {str(e)}", "error")
            return render_template("pension_form.html", **_form_context())

    return render_template("pension_form.html", **_form_context())


@pensions_bp.route("/pensions/edit/<pension_id>", methods=["GET", "POST"])
def edit(pension_id: str) -> str:
    """Display form to edit pension or save submitted form."""
    store = PensionStore()
    pension = store.get_by_id(pension_id)

    if pension is None:
        flash("Pension not found", "error")
        return redirect(url_for("pensions.index"))

    if request.method == "POST":
        new_pension = _pension_from_form()
        if new_pension is None:
            context = _form_context()
            context["pension"] = pension
            return render_template("pension_form.html", **context)

        try:
            new_pension.id = pension.id  # Preserve ID when updating
            store.update(new_pension)
            flash(
                f"Pension '{new_pension.provider}' for {new_pension.owner} updated successfully.",
                "success",
            )
            return redirect(url_for("pensions.index"))
        except (ValueError, OSError, sqlite3.Error) as e:
            flash(f"Error updating pension: {str(e)}", "error")
            context = _form_context()
            context["pension"] = pension
            return render_template("pension_form.html", **context)

    context = _form_context()
    context["pension"] = pension
    return render_template("pension_form.html", **context)


@pensions_bp.route("/pensions/view/<pension_id>")
def view(pension_id: str) -> str:
    """Display pension detail with projected growth chart."""
    store = PensionStore()
    pension = store.get_by_id(pension_id)

    if pension is None:
        flash("Pension not found", "error")
        return redirect(url_for("pensions.index"))
    base_ccy = get_base_currency()
    retirement_date = get_owner_retirement_dates().get(pension.owner)

    # Convert pension values to base currency
    converted = _convert_pension_to_base_currency(pension, base_ccy)
    converted_pot = converted["pot_value"]
    converted_contrib = converted["annual_contribution"]

    # If no retirement date set, render view without projection
    if retirement_date is None:
        return render_template(
            "pension_view.html",
            pension=pension,
            converted_pot_value=converted_pot,
            converted_annual_contribution=converted_contrib,
            base_ccy=base_ccy,
            retirement_date=None,
            years_to_retire=None,
        )

    # Calculate years to retirement
    today = date.today()
    years_to_retire = (retirement_date.year - today.year) - (
        1 if (today.month, today.day) > (retirement_date.month, retirement_date.day) else 0
    )

    # If retirement date is in the past, show it but no projections
    if years_to_retire < 0:
        return render_template(
            "pension_view.html",
            pension=pension,
            converted_pot_value=converted_pot,
            converted_annual_contribution=converted_contrib,
            base_ccy=base_ccy,
            retirement_date=retirement_date,
            years_to_retire=None,
        )

    # Generate projections using converted values
    projections = _project_pension_growth(
        converted_pot,
        converted_contrib,
        years_to_retire,
    )

    # Compute year breakdown (create temporary pension with converted values)
    temp_pension = Pension(
        provider=pension.provider,
        owner=pension.owner,
        pot_value=converted_pot,
        currency=base_ccy,
        start_date=pension.start_date,
        annual_contribution=converted_contrib,
        notes=pension.notes,
    )

    # Calculate derived values for template
    max_projected_value = max(projections)
    growth_amount = projections[-1] - converted_pot - (
        converted_contrib * Decimal(years_to_retire)
    )

    return render_template(
        "pension_view.html",
        pension=pension,
        converted_pot_value=converted_pot,
        converted_annual_contribution=converted_contrib,
        base_ccy=base_ccy,
        retirement_date=retirement_date,
        years_to_retire=years_to_retire,
        projected_final=float(projections[-1]),
        growth_amount=float(growth_amount),
        max_projected_value=float(max_projected_value),
        max_years=max(years_to_retire, 1),
        projection_points=[
            (year, float(projections[year])) for year in range(years_to_retire + 1)
        ],
        year_breakdown=_compute_year_breakdown(
            temp_pension, projections, years_to_retire
        ),
        chart_years=list(range(years_to_retire + 1)),
    )


@pensions_bp.route("/pensions/delete/<pension_id>", methods=["POST"])
def delete(pension_id: str) -> str:
    """Delete a pension by UUID."""
    store = PensionStore()
    pension = store.get_by_id(pension_id)

    if pension is None:
        flash("Pension not found", "error")
        return redirect(url_for("pensions.index"))

    try:
        store.delete(pension_id)
        flash(
            f"Pension '{pension.provider}' for {pension.owner} deleted successfully.",
            "success",
        )
    except (ValueError, OSError, sqlite3.Error) as e:
        flash(f"Error deleting pension: {str(e)}", "error")

    return redirect(url_for("pensions.index"))
