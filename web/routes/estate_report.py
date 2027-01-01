"""Blueprint for the Partner Estate Report — on-demand standalone financial summary."""

import logging
import os
import re
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from flask import Blueprint, flash, redirect, render_template, send_file, url_for

from mymoney.app_config import get_base_currency
from mymoney.cash_store import CashStore
from mymoney.data_store import DataStore
from mymoney.pension_store import PensionStore
from mymoney.price_cache import PriceCache
from mymoney.price_fetcher import fetch_fx_rate
from mymoney.property_store import PropertyStore

LOG = logging.getLogger(__name__)

REPORTS_PATH = Path(__file__).resolve().parent.parent.parent / "reports"
REPORT_GLOB = "estate_report_*.html"
REPORT_FILENAME_RE = re.compile(r"^estate_report_\d{8}_\d{6}\.html$")

estate_report_bp = Blueprint("estate_report", __name__)


# ── Helpers ────────────────────────────────────────────────────────────────────


def _is_safe_filename(filename: str) -> bool:
    """Return True only if filename matches the estate report pattern."""
    return bool(REPORT_FILENAME_RE.match(filename))


def _convert(amount: Decimal, currency: str, base_ccy: str) -> Decimal:
    """Convert amount to base currency; returns amount unchanged on FX failure."""
    if currency == base_ccy:
        return amount
    rate: Optional[Decimal] = fetch_fx_rate(currency, base_ccy)
    return amount * rate if rate else amount


def _build_cash_rows(cash_list: list, base_ccy: str) -> Tuple[List[Dict], Decimal]:
    """Return (rows, total) for the Cash & Savings section."""
    rows: List[Dict] = []
    total = Decimal("0")
    for account in cash_list:
        value = _convert(account.balance, account.currency, base_ccy)
        rows.append({
            "institution": account.institution,
            "owner": account.owner,
            "currency": account.currency,
            "balance": account.balance,
            "value_base": value,
        })
        total += value
    return rows, total


def _build_investment_rows(investments: list, base_ccy: str) -> Tuple[List[Dict], Decimal]:
    """Return (rows, total) for the Investments section (stocks and ETFs)."""
    rows: List[Dict] = []
    total = Decimal("0")
    for asset in investments:
        price = PriceCache.get_latest_price(asset.symbol)
        value = _convert(asset.shares * price, asset.currency, base_ccy) if price else Decimal("0")
        rows.append({
            "owner": asset.owner,
            "platform": asset.platform,
            "symbol": asset.symbol,
            "description": asset.description,
            "asset_type": asset.asset_type,
            "shares": asset.shares,
            "value_base": value,
        })
        total += value
    rows.sort(key=lambda r: (r["owner"], r["platform"], r["symbol"]))
    return rows, total


def _build_property_rows(properties: list, base_ccy: str) -> Tuple[List[Dict], Decimal]:
    """Return (rows, total) for the Property section."""
    rows: List[Dict] = []
    total = Decimal("0")
    for prop in properties:
        value = _convert(prop.current_value, prop.currency, base_ccy)
        rows.append({
            "name": prop.property_name,
            "owners": ", ".join(prop.owners),
            "purchase_date": prop.purchase_date,
            "purchase_price": _convert(prop.purchase_price, prop.currency, base_ccy),
            "current_value": value,
        })
        total += value
    return rows, total


def _build_pension_rows(pensions: list, base_ccy: str) -> Tuple[List[Dict], Decimal]:
    """Return (rows, total) for the Pensions section."""
    rows: List[Dict] = []
    total = Decimal("0")
    for pension in pensions:
        value = _convert(pension.pot_value, pension.currency, base_ccy)
        rows.append({
            "provider": pension.provider,
            "owner": pension.owner,
            "pot_value": value,
            "annual_contribution": _convert(
                pension.annual_contribution, pension.currency, base_ccy
            ),
            "notes": pension.notes,
        })
        total += value
    return rows, total


def _build_rsu_rows(rsus: list, base_ccy: str) -> Tuple[List[Dict], Decimal]:
    """Return (rows, total) for the Equity (Granted RSUs) section."""
    rows: List[Dict] = []
    total = Decimal("0")
    for asset in rsus:
        price = PriceCache.get_latest_price(asset.symbol)
        value = _convert(asset.shares * price, asset.currency, base_ccy) if price else Decimal("0")
        rows.append({
            "owner": asset.owner,
            "symbol": asset.symbol,
            "description": asset.description,
            "platform": asset.platform,
            "shares": asset.shares,
            "grant_price": asset.purchase_price,
            "grant_date": asset.date,
            "value_base": value,
        })
        total += value
    return rows, total


def _compute_sections(base_ccy: str) -> Dict:
    """Load all stores and build all report sections in one pass."""
    all_assets = DataStore().load_all()
    cash_rows, cash_total = _build_cash_rows(CashStore().load_all(), base_ccy)
    inv_rows, inv_total = _build_investment_rows(
        [a for a in all_assets if a.asset_type in ("S", "E")], base_ccy
    )
    prop_rows, prop_total = _build_property_rows(PropertyStore().load_all(), base_ccy)
    pension_rows, pension_total = _build_pension_rows(PensionStore().load_all(), base_ccy)
    rsu_rows, rsu_total = _build_rsu_rows(
        [a for a in all_assets if a.asset_type == "R"], base_ccy
    )
    return {
        "cash_rows": cash_rows, "cash_total": cash_total,
        "inv_rows": inv_rows, "inv_total": inv_total,
        "prop_rows": prop_rows, "prop_total": prop_total,
        "pension_rows": pension_rows, "pension_total": pension_total,
        "rsu_rows": rsu_rows, "rsu_total": rsu_total,
        "grand_total": cash_total + inv_total + prop_total + pension_total + rsu_total,
    }


def _generate_estate_html() -> Tuple[bool, str]:
    """Render the estate report template and write it atomically to reports/."""
    base_ccy = get_base_currency()
    generated_at = datetime.utcnow()
    sections = _compute_sections(base_ccy)

    html = render_template(
        "estate_report_document.html",
        generated_at=generated_at,
        base_currency=base_ccy,
        **sections,
    )

    REPORTS_PATH.mkdir(parents=True, exist_ok=True)
    timestamp = generated_at.strftime("%Y%m%d_%H%M%S")
    filename = f"estate_report_{timestamp}.html"
    dest = REPORTS_PATH / filename

    fd, tmp = tempfile.mkstemp(dir=REPORTS_PATH, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(html)
        Path(tmp).replace(dest)
    except Exception:  # pylint: disable=broad-except
        os.unlink(tmp)
        raise

    LOG.info("Estate report generated: %s", filename)
    return True, filename


def _list_saved_reports() -> List[Dict]:
    """Return saved estate reports sorted newest-first."""
    if not REPORTS_PATH.exists():
        return []
    reports: List[Dict] = []
    for report_file in sorted(REPORTS_PATH.glob(REPORT_GLOB), reverse=True):
        size_kb = report_file.stat().st_size / 1024
        try:
            ts_str = "_".join(report_file.stem.split("_")[2:])
            display_date = datetime.strptime(ts_str, "%Y%m%d_%H%M%S").strftime(
                "%d %b %Y at %H:%M UTC"
            )
        except (ValueError, IndexError):
            display_date = report_file.name
        reports.append({
            "filename": report_file.name,
            "display_date": display_date,
            "size_kb": f"{size_kb:.1f}",
        })
    return reports


# ── Routes ─────────────────────────────────────────────────────────────────────


@estate_report_bp.route("/reports/partner-estate-report")
def estate_report_index() -> str:
    """Display the partner estate report management page."""
    return render_template("estate_report.html", reports=_list_saved_reports())


@estate_report_bp.route("/reports/partner-estate-report/generate", methods=["POST"])
def estate_report_generate():
    """Generate a new estate report and redirect back to the management page."""
    try:
        _, filename = _generate_estate_html()
        flash(f"Report generated: {filename}", "success")
    except Exception as e:  # pylint: disable=broad-except
        LOG.exception("Estate report generation failed")
        flash(f"Failed to generate report: {str(e)}", "error")
    return redirect(url_for("estate_report.estate_report_index"))


@estate_report_bp.route("/reports/partner-estate-report/view/<filename>")
def estate_report_view(filename: str):
    """Serve a saved estate report as a standalone HTML file."""
    if not _is_safe_filename(filename):
        flash("Invalid report filename.", "error")
        return redirect(url_for("estate_report.estate_report_index"))
    report_path = REPORTS_PATH / filename
    if not report_path.exists():
        flash("Report not found.", "error")
        return redirect(url_for("estate_report.estate_report_index"))
    return send_file(report_path, mimetype="text/html")


@estate_report_bp.route("/reports/partner-estate-report/delete/<filename>", methods=["POST"])
def estate_report_delete(filename: str):
    """Delete a saved estate report."""
    if not _is_safe_filename(filename):
        flash("Invalid report filename.", "error")
        return redirect(url_for("estate_report.estate_report_index"))
    report_path = REPORTS_PATH / filename
    if report_path.exists():
        report_path.unlink()
        flash("Report deleted.", "success")
    else:
        flash("Report not found.", "error")
    return redirect(url_for("estate_report.estate_report_index"))
