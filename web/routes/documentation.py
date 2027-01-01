"""Documentation pages route.

Provides in-app documentation with 4 main sections:
- Getting Started & Overview
- Features & How-To Guide
- Configuration & Settings
- FAQ & Troubleshooting
"""

from flask import Blueprint, render_template

from mymoney.changelog import load_releases

docs_bp = Blueprint("docs", __name__)


@docs_bp.route("/documentation")
def index() -> str:
    """Display comprehensive in-app documentation."""
    return render_template("documentation.html")


@docs_bp.route("/changelog")
def changelog() -> str:
    """Show what changed in each release, taken from CHANGELOG.md."""
    return render_template("changelog.html", releases=load_releases())
