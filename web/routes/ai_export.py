"""AI export review: the household's figures as Markdown to paste into an AI assistant."""

from datetime import date
from urllib.parse import urlsplit

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for

from mymoney.ai_export import build_export
from mymoney.ai_export_data import household_wrappers
from mymoney.ai_export_profile import FIELDS, WRAPPERS, load_profile, save_profile

ai_export_bp = Blueprint("ai_export", __name__)


@ai_export_bp.route("/reports/ai-export-review", methods=["GET"])
def index() -> str:
    """Show the export and the form for details the app does not otherwise hold."""
    data = build_export()
    return render_template(
        "ai_export_review.html",
        export=data["markdown"],
        totals=data["totals"],
        lot_count=len(data["lots"]) + len(data["vested"]),
        gaps=data["gaps"],
        missing=data["missing"],
        base_ccy=data["base"],
        profile=load_profile(),
        fields=FIELDS,
        wrapper_choices=WRAPPERS,
        accounts=household_wrappers(),
    )


@ai_export_bp.route("/reports/ai-export-review", methods=["POST"])
def save() -> Response:
    """Save the extra details, refusing a form posted from another site."""
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        abort(403)
    count = len(household_wrappers())
    wrappers = {request.form.get(f"account-{i}", ""): request.form.get(f"wrapper-{i}", "")
                for i in range(count)}
    save_profile(request.form, wrappers, request.form.get("liabilities", ""))
    flash("Details saved. The export is up to date.", "success")
    return redirect(url_for("ai_export.index"))


@ai_export_bp.route("/reports/ai-export-review/download", methods=["GET"])
def download() -> Response:
    """Download the export as a Markdown file."""
    name = f"net-worth-export-{date.today().isoformat()}.md"
    return Response(
        build_export()["markdown"],
        mimetype="text/markdown",
        headers={"Content-Disposition": f"attachment; filename={name}"},
    )
