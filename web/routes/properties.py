"""Flask Blueprint for property management."""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Mapping, Optional, Tuple

from flask import Blueprint, flash, redirect, render_template, request, url_for

from mymoney import optional_fields
from mymoney.optional_fields import PROPERTY_FIELDS
from mymoney.app_config import get_base_currency, get_owner_order
from mymoney.models import VALID_CURRENCIES
from mymoney.price_fetcher import fetch_fx_rate
from mymoney.property_model import Property
from mymoney.property_store import PropertyStore

properties_bp = Blueprint("properties", __name__)


def _property_from_form(form: Mapping[str, str],
                        owners: List[str]) -> Optional[Property]:
    """Parse a submitted form into a Property; flash validation errors on failure."""
    try:
        return Property(
            property_name=form["property_name"].strip(),
            purchase_date=date.fromisoformat(form["purchase_date"]),
            purchase_price=Decimal(form["purchase_price"]),
            current_value=Decimal(form["current_value"]),
            currency=form["currency"].upper(),
            owners=owners,
            **optional_fields.load(PROPERTY_FIELDS, form),
        )
    except (ValueError, InvalidOperation, KeyError) as exc:
        flash(str(exc), "error")
        return None


def _owner_shares(
    props: List[Property], base_ccy: str
) -> Tuple[Dict[str, Decimal], Decimal, List[str]]:
    """Split each property's value equally between its owners, in the base currency.

    Returns the total per owner, the overall total, and the currencies left out
    because no exchange rate was available.
    """
    rates = {ccy: fetch_fx_rate(ccy, base_ccy) for ccy in {p.currency for p in props}}
    shares: Dict[str, Decimal] = {}
    total = Decimal("0")
    for prop in props:
        rate = rates[prop.currency]
        if rate is None:
            continue
        total += prop.current_value * rate
        for owner in prop.owners:
            shares[owner] = shares.get(owner, Decimal("0")) + prop.value_per_owner * rate
    return shares, total, sorted(ccy for ccy, rate in rates.items() if rate is None)


def _property_today(props: List[Property], owner: str,
                    base_ccy: str) -> Dict[str, Optional[Decimal]]:
    """Value, price paid and mortgages of the shown properties, or of one owner's shares.

    Properties without an exchange rate are left out, as they are from the totals.
    The mortgage is None when no shown property has one entered.
    """
    rates = {ccy: fetch_fx_rate(ccy, base_ccy) for ccy in {p.currency for p in props}}
    value = bought = mortgage = Decimal("0")
    has_mortgage = False
    for prop in props:
        rate = rates[prop.currency]
        if rate is None:
            continue
        if owner != "Everyone":
            rate /= len(prop.owners)
        value += prop.current_value * rate
        bought += prop.purchase_price * rate
        if prop.mortgage is not None:
            has_mortgage = True
            mortgage += prop.mortgage * rate
    return {"value": value, "bought": bought, "mortgage": mortgage if has_mortgage else None}


@properties_bp.route("/properties")
def index() -> str:
    """List all properties with optional owner filter."""
    props = PropertyStore().load_all()
    owner_order = get_owner_order()
    selected_owner = request.args.get("owner", "Everyone")
    base_ccy = get_base_currency()
    shares, household, missing_rates = _owner_shares(props, base_ccy)

    # Filter by owner if not "Everyone"
    if selected_owner != "Everyone":
        props = [p for p in props if selected_owner in p.owners]
        shares = {o: v for o, v in shares.items() if o == selected_owner}
        total = shares.get(selected_owner, Decimal("0"))
    else:
        total = household

    return render_template(
        "properties.html",
        properties=list(enumerate(props)),
        owner_order=owner_order,
        selected_owner=selected_owner,
        base_ccy=base_ccy,
        owner_shares=shares,
        household=household,
        total=total,
        missing_rates=missing_rates,
        today=_property_today(props, selected_owner, base_ccy),
    )


@properties_bp.route("/properties/add", methods=["GET", "POST"])
def add():
    """Add a new property."""
    all_owners = get_owner_order()
    if request.method == "POST":
        chosen = request.form.getlist("owners")
        prop = _property_from_form(request.form, chosen)
        if prop is not None:
            PropertyStore().upsert(prop)
            flash(f"Saved {prop.property_name}.", "success")
            return redirect(url_for("properties.index"))
    return render_template(
        "property_form.html",
        title="Add property",
        action=url_for("properties.add"),
        form=dict(request.form),
        currencies=VALID_CURRENCIES,
        all_owners=all_owners,
    )


@properties_bp.route("/properties/edit/<property_id>", methods=["GET", "POST"])
def edit(property_id: str):
    """Edit an existing property by UUID."""
    store = PropertyStore()
    prop = store.get_by_id(property_id)
    if prop is None:
        flash("Property not found.", "error")
        return redirect(url_for("properties.index"))
    all_owners = get_owner_order()
    if request.method == "POST":
        chosen = request.form.getlist("owners")
        new_prop = _property_from_form(request.form, chosen)
        if new_prop is not None:
            new_prop.id = prop.id  # Preserve ID when updating
            store.update(new_prop)
            flash(f"Updated {new_prop.property_name}.", "success")
            return redirect(url_for("properties.index"))
    form = {
        "property_name": prop.property_name,
        "purchase_date": prop.purchase_date.isoformat(),
        "purchase_price": str(prop.purchase_price),
        "current_value": str(prop.current_value),
        "currency": prop.currency,
        "owners": prop.owners,
        **optional_fields.dump(PROPERTY_FIELDS, prop),
    }
    return render_template(
        "property_form.html",
        title="Edit property",
        action=url_for("properties.edit", property_id=property_id),
        form=form,
        prop=prop,
        currencies=VALID_CURRENCIES,
        all_owners=all_owners,
    )


@properties_bp.route("/properties/delete/<property_id>", methods=["POST"])
def delete(property_id: str):
    """Delete a property by UUID."""
    store = PropertyStore()
    prop = store.get_by_id(property_id)
    if prop is not None:
        store.delete(property_id)
        flash(f"Deleted {prop.property_name}.", "success")
    else:
        flash("Property not found.", "error")
    return redirect(url_for("properties.index"))
