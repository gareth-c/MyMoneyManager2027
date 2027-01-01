"""The Migrate to v3 page: the only page while version 2 data waits to be migrated."""

import csv
import logging
import sqlite3
from typing import Any

from flask import Blueprint, redirect, render_template, request, url_for

from mymoney import db, migration

LOG = logging.getLogger(__name__)

migrate_bp = Blueprint("migrate", __name__)

# Reachable while the migration is waiting, besides static files
_OPEN = ("migrate.index", "auth.login", "auth.setup", "auth.logout", "static")


def require_migration() -> Any:
    """Send every other page to the migration until it has run."""
    if request.endpoint not in _OPEN and db.needs_migration():
        return redirect(url_for("migrate.index"))
    return None


@migrate_bp.route("/migrate", methods=["GET", "POST"])
def index() -> Any:
    """Explain the migration, run it when asked and show what was imported."""
    if not db.needs_migration():
        return redirect(url_for("main.index"))
    problems, result = [], None
    if request.method == "POST":
        try:
            result = migration.migrate()
        except migration.AlreadyMigrated:
            return redirect(url_for("main.index"))
        except migration.MigrationError as exc:
            problems = exc.problems
        except (OSError, ValueError, csv.Error, sqlite3.Error, db.SchemaError) as exc:
            LOG.error("Migration failed: %s", exc, exc_info=True)
            problems = [f"{type(exc).__name__}: {exc}"]
    return render_template("migrate.html", problems=problems, result=result)
