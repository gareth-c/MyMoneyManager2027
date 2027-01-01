"""Flask web application factory for MyMoneyManager."""

import json
import logging
import os
import secrets
from pathlib import Path

from flask import Flask

from mymoney import db, optional_fields
from web import csrf
from web.routes.migrate import require_migration

_log = logging.getLogger(__name__)


def _load_version() -> dict:
    """Load version from version.json file."""
    version_file = Path(__file__).parent.parent / "version.json"
    try:
        with open(version_file, encoding="utf-8") as f:
            ver = json.load(f)
        return {
            "label": f"{ver['year']}.{ver['month']:02d} Build {ver['build']}",
            **ver,
        }
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return {"label": "unknown", "year": 0, "month": 0, "build": 0}


def _register_blueprints(app: Flask) -> None:  # pylint: disable=too-many-locals
    """Register all route blueprints with the Flask application."""
    from web.routes.auth import auth_bp  # pylint: disable=import-outside-toplevel
    from web.routes.migrate import migrate_bp  # pylint: disable=import-outside-toplevel
    from web.routes.main import main_bp  # pylint: disable=import-outside-toplevel
    from web.routes.investments import investments_bp  # pylint: disable=import-outside-toplevel
    from web.routes.cash import cash_bp  # pylint: disable=import-outside-toplevel
    from web.routes.properties import properties_bp  # pylint: disable=import-outside-toplevel
    from web.routes.pensions import pensions_bp  # pylint: disable=import-outside-toplevel
    from web.routes.future_rsus import future_rsus_bp  # pylint: disable=import-outside-toplevel
    from web.routes.heatmap import create_blueprint as create_heatmap_bp  # pylint: disable=import-outside-toplevel
    from web.routes.reports import create_blueprint as create_reports_bp  # pylint: disable=import-outside-toplevel
    from web.routes.xday_performance import create_blueprint as create_xday_bp  # pylint: disable=import-outside-toplevel
    from web.routes.settings import settings_bp  # pylint: disable=import-outside-toplevel
    from web.routes.documentation import docs_bp  # pylint: disable=import-outside-toplevel
    from web.routes.estate_report import estate_report_bp  # pylint: disable=import-outside-toplevel
    from web.routes.portfolio_analyser import portfolio_analyser_bp  # pylint: disable=import-outside-toplevel
    from web.routes.ai_export import ai_export_bp  # pylint: disable=import-outside-toplevel

    app.register_blueprint(auth_bp)
    app.register_blueprint(migrate_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(investments_bp)
    app.register_blueprint(cash_bp)
    app.register_blueprint(properties_bp)
    app.register_blueprint(pensions_bp)
    app.register_blueprint(future_rsus_bp)
    app.register_blueprint(create_heatmap_bp())
    app.register_blueprint(create_reports_bp())
    app.register_blueprint(create_xday_bp())
    app.register_blueprint(settings_bp)
    app.register_blueprint(docs_bp)
    app.register_blueprint(estate_report_bp)
    app.register_blueprint(portfolio_analyser_bp)
    app.register_blueprint(ai_export_bp)


def create_app() -> Flask:
    """Create and configure the Flask application."""
    if not db.needs_migration():
        with db.connect():  # create or upgrade the database before serving
            pass

    app = Flask(__name__, template_folder="templates")
    _secret = os.environ.get("FLASK_SECRET_KEY")
    if not _secret:
        _secret = secrets.token_hex(32)
        _log.warning(
            "FLASK_SECRET_KEY is not set — using a random key. "
            "Sessions will not survive restarts. Set FLASK_SECRET_KEY in your environment."
        )
    app.secret_key = _secret
    app.permanent_session_lifetime = 86400 * 30  # 30 days

    app.jinja_env.globals.update(optional_specs=optional_fields.SPECS,
                                 optional_dump=optional_fields.dump)
    _register_blueprints(app)

    # Add before_request hook to enforce authentication
    @app.before_request
    def enforce_auth():  # pylint: disable=unused-variable
        """Redirect unauthenticated users to login or setup page."""
        from flask import request, redirect, url_for, session  # pylint: disable=import-outside-toplevel
        from mymoney.auth import is_auth_enabled, is_auth_configured  # pylint: disable=import-outside-toplevel

        # Skip auth check for auth routes and static files
        auth_endpoints = ("auth.login", "auth.setup", None)
        if request.endpoint in auth_endpoints or request.path.startswith("/static"):
            return None

        # If auth is disabled, allow all requests
        if not is_auth_enabled():
            return None

        # If auth is enabled but not configured, redirect to setup
        if not is_auth_configured():
            return redirect(url_for("auth.setup"))

        # Check if user is authenticated
        if not session.get("authenticated"):
            return redirect(url_for("auth.login", next=request.url))

        return None

    # After the sign-in check, so a signed-out visitor is redirected first
    csrf.init_app(app)
    app.before_request(require_migration)

    # Register custom Jinja filters
    @app.template_filter("currency_fmt")
    def format_currency(value: float) -> str:
        """Format number with thousand separators and 2 decimal places."""
        return f"{value:,.2f}"

    @app.template_filter("currency_symbol")
    def currency_to_symbol(code: str) -> str:
        """Convert currency code to symbol."""
        symbols = {"USD": "$", "EUR": "€", "GBP": "£"}
        return symbols.get(code, code)

    # Register Jinja globals
    app.jinja_env.globals.update(max=max, min=min, abs=abs)

    # Register context processors
    @app.context_processor
    def inject_version() -> dict:
        """Inject app version into all templates."""
        return {"app_version": _load_version()}

    @app.context_processor
    def inject_owner_order() -> dict:
        """Inject owner order into all templates."""
        from mymoney.app_config import get_owner_order  # pylint: disable=import-outside-toplevel
        return {"owner_order": get_owner_order()}

    @app.template_global()
    def url_for_owner(endpoint: str, **kwargs) -> str:
        """Generate URL with owner parameter preserved."""
        from flask import request, url_for as flask_url_for  # pylint: disable=import-outside-toplevel
        owner = request.args.get("owner")
        if owner and "owner" not in kwargs:
            kwargs["owner"] = owner
        return flask_url_for(endpoint, **kwargs)

    return app
