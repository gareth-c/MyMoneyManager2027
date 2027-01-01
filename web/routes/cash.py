"""Flask Blueprint for cash and savings account management."""

from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Mapping, Optional, Tuple, Union

from flask import Blueprint, flash, redirect, render_template, request, url_for

from mymoney import optional_fields
from mymoney.optional_fields import CASH_FIELDS
from mymoney.app_config import (
    get_base_currency,
    get_dirt_tax_percentage,
    get_owner_order,
)
from mymoney.cash_model import ACCOUNT_TYPES, CashAccount
from mymoney.cash_store import CashStore
from mymoney.models import VALID_CURRENCIES
from mymoney.price_fetcher import fetch_fx_rate

cash_bp = Blueprint("cash", __name__)


def _account_from_form(form: Mapping[str, str]) -> Optional[CashAccount]:
    """Parse a submitted form into a CashAccount; flash validation errors on failure."""
    try:
        account_type = form["account_type"].strip()
        maturity_date = None
        if account_type == "Deposit":
            if not form.get("maturity_date"):
                raise ValueError("Maturity date is required for Deposit accounts.")
            maturity_date = date.fromisoformat(form["maturity_date"])

        return CashAccount(
            owner=form["owner"].strip(),
            institution=form["institution"].strip(),
            currency=form["currency"].upper(),
            balance=Decimal(form["balance"]),
            apr=Decimal(form["apr"]),
            date_updated=date.fromisoformat(form["date_updated"]),
            account_type=account_type,
            maturity_date=maturity_date,
            **optional_fields.load(CASH_FIELDS, form),
        )
    except (ValueError, InvalidOperation, KeyError) as exc:
        flash(str(exc), "error")
        return None


def _group_accounts_by_owner(
    accounts: List[CashAccount],
) -> Dict[str, List[CashAccount]]:
    """Group accounts by owner."""
    owner_order = get_owner_order()
    grouped: Dict[str, List[CashAccount]] = {owner: [] for owner in owner_order}
    for acc in accounts:
        if acc.owner not in grouped:
            grouped[acc.owner] = []
        grouped[acc.owner].append(acc)
    return grouped


def _calculate_owner_metrics(
    accounts: List[CashAccount],
) -> Dict[str, Union[Decimal, float, str]]:
    """Calculate metrics for a filtered list of accounts."""
    metrics: Dict[str, Union[Decimal, float, str]] = {
        "total_value": Decimal("0"),
        "return_percent": 0.0,
        "dirt_tax_value": Decimal("0"),
        "highest_return_bank": "—",
        "highest_return_apr": Decimal("0"),
    }
    if not accounts:
        return metrics

    total_balance = sum((acc.balance for acc in accounts), Decimal("0"))
    total_annual_interest = sum(
        (acc.annual_interest for acc in accounts), Decimal("0")
    )

    # Find highest APR account
    highest_acc = max((acc for acc in accounts), key=lambda x: x.apr, default=None)
    metrics["highest_return_bank"] = highest_acc.institution if highest_acc else "—"
    metrics["highest_return_apr"] = highest_acc.apr if highest_acc else Decimal("0")
    metrics["total_value"] = total_balance

    # Calculate return percentage (annual interest / balance * 100)
    if total_balance > 0:
        return_pct = float((total_annual_interest / total_balance) * 100)
        metrics["return_percent"] = return_pct

    # Calculate DIRT tax value
    dirt_rate = Decimal(str(get_dirt_tax_percentage())) / Decimal("100")
    metrics["dirt_tax_value"] = total_annual_interest * dirt_rate

    return metrics


def _to_base_currency(
    accounts: List[CashAccount], base_ccy: str
) -> Tuple[List[CashAccount], List[str]]:
    """Return copies of the accounts with balances converted to the base currency.

    Accounts whose exchange rate is unavailable are left out, so that different
    currencies are never added together. Their currency codes are returned too.
    """
    rates = {ccy: fetch_fx_rate(ccy, base_ccy) for ccy in {a.currency for a in accounts}}
    converted = [
        replace(a, balance=a.balance * rates[a.currency], currency=base_ccy)
        for a in accounts
        if rates[a.currency] is not None
    ]
    return converted, sorted(ccy for ccy, rate in rates.items() if rate is None)


@cash_bp.route("/cash")
def index() -> str:  # pylint: disable=too-many-locals
    """List all cash and savings accounts with optional owner filtering."""
    owner_order = get_owner_order()
    selected_owner = request.args.get("owner", "Everyone")
    all_accounts = CashStore().load_all()

    # Filter accounts by selected owner
    accounts = all_accounts
    if selected_owner != "Everyone":
        accounts = [acc for acc in all_accounts if acc.owner == selected_owner]

    base_ccy = get_base_currency()
    grouped = _group_accounts_by_owner(accounts)
    owner_totals: Dict[str, Dict[str, Decimal]] = {}

    missing_rates: List[str] = []
    for owner, owner_accounts in grouped.items():
        owner_accounts, missing = _to_base_currency(owner_accounts, base_ccy)
        missing_rates = sorted(set(missing_rates) | set(missing))
        total_balance = Decimal("0")
        total_monthly = Decimal("0")
        total_annual = Decimal("0")
        for acc in owner_accounts:
            total_balance += acc.balance
            total_monthly += acc.monthly_interest
            total_annual += acc.annual_interest
        owner_totals[owner] = {
            "balance": total_balance,
            "monthly_interest": total_monthly,
            "annual_interest": total_annual,
        }

    # Calculate metrics for selected owner view
    metrics = (
        _calculate_owner_metrics(_to_base_currency(accounts, base_ccy)[0])
        if selected_owner != "Everyone"
        else {
            "total_value": Decimal("0"),
            "return_percent": 0.0,
            "dirt_tax_value": Decimal("0"),
            "highest_return_bank": "—",
            "highest_return_apr": Decimal("0"),
        }
    )

    # Include all owners (configured + dynamic from imported data)
    all_owners = sorted(set(owner_order) | set(grouped.keys()))

    return render_template(
        "cash.html",
        grouped_accounts=grouped,
        owner_totals=owner_totals,
        owner_order=all_owners,
        selected_owner=selected_owner,
        total_accounts=len(accounts),
        base_ccy=base_ccy,
        metrics=metrics,
        missing_rates=missing_rates,
        dirt_tax_percentage=get_dirt_tax_percentage(),
    )


@cash_bp.route("/cash/add", methods=["GET", "POST"])
def add():
    """Add a new cash account."""
    if request.method == "POST":
        account = _account_from_form(request.form)
        if account is not None:
            CashStore().upsert(account)
            flash(f"Saved {account.institution} account.", "success")
            return redirect(url_for("cash.index"))
    return render_template(
        "cash_form.html",
        title="Add cash account",
        action=url_for("cash.add"),
        form=dict(request.form),
        currencies=VALID_CURRENCIES,
        account_types=ACCOUNT_TYPES,
        owners=get_owner_order(),
    )


@cash_bp.route("/cash/edit/<account_id>", methods=["GET", "POST"])
def edit(account_id: str):
    """Edit an existing cash account by UUID."""
    store = CashStore()
    account = store.get_by_id(account_id)
    if account is None:
        flash("Account not found.", "error")
        return redirect(url_for("cash.index"))
    if request.method == "POST":
        new_account = _account_from_form(request.form)
        if new_account is not None:
            new_account.id = account.id  # Preserve ID when updating
            store.update(new_account)
            flash(f"Updated {new_account.institution} account.", "success")
            return redirect(url_for("cash.index"))
    form = {
        "owner": account.owner, "institution": account.institution,
        "currency": account.currency, "balance": str(account.balance),
        "apr": str(account.apr), "date_updated": account.date_updated.isoformat(),
        "account_type": account.account_type,
        "maturity_date": account.maturity_date.isoformat() if account.maturity_date else "",
        **optional_fields.dump(CASH_FIELDS, account),
    }
    return render_template(
        "cash_form.html",
        title="Edit cash account",
        action=url_for("cash.edit", account_id=account_id),
        form=form,
        account=account,
        currencies=VALID_CURRENCIES,
        account_types=ACCOUNT_TYPES,
        owners=get_owner_order(),
    )


@cash_bp.route("/cash/delete/<account_id>", methods=["POST"])
def delete(account_id: str):
    """Delete a cash account by UUID."""
    store = CashStore()
    account = store.get_by_id(account_id)
    if account is not None:
        store.delete(account_id)
        flash(f"Deleted {account.institution} account.", "success")
    else:
        flash("Account not found.", "error")
    return redirect(url_for("cash.index"))
