"""Flask Blueprint for application settings management."""

import io
import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml
from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for

from mymoney import optional_fields
from mymoney.optional_fields import USER_FIELDS
from mymoney.atomic_file import write_atomic
from mymoney.app_config import (
    get_capital_gains_tax_percentage,
    get_deemed_disposal_tax_percentage,
    get_dirt_tax_percentage,
    get_income_tax_percentage,
    get_inflation_percentage,
    get_pension_target_age,
    get_owner_order,
)
from mymoney.data_archive import (
    create_backup_zip, create_export_zip, import_from_zip, validate_import_zip,
)
from mymoney.owners import delete_owner_records, owners_with_records
from mymoney.user_model import User
from mymoney.user_store import UserStore

LOG = logging.getLogger(__name__)

settings_bp = Blueprint("settings", __name__)

CONFIG_PATH = Path("config/config.yaml")
SCHEDULER_LOG_PATH = Path("data/logs/scheduler_log.json")
BACKUP_PATH = Path("data/backups")
VALID_CURRENCIES = ("USD", "EUR", "GBP")
DEFAULT_MAX_BACKUPS = 10
_PERCENTAGE_FIELDS = (
    "income_tax_percentage",
    "capital_gains_tax_percentage",
    "deemed_disposal_tax_percentage",
    "inflation_percentage",
    "dirt_tax_percentage",
    "pension_target_age",
)

SCHEDULED_JOBS = [
    {"name": "Monthly Price Update", "schedule": "1st of month at 02:00 UTC", "cron": "0 2 1 * *"},
    {"name": "Hourly Price Update", "schedule": "Hourly 07:00-22:00 UTC", "cron": "0 7-22 * * *"},
    {"name": "Net Worth Snapshot", "schedule": "Every day at 01:00 UTC", "cron": "0 1 * * *"},
    {"name": "Net Worth Cache Update", "schedule": "Every 4 hours", "cron": "0 0-23/4 * * *"},
    {"name": "Automated Backup", "schedule": "Daily at configured time", "cron": "0 * * * *"},
    {
        "name": "Daily Net Worth Recording",
        "schedule": "Every day at 23:55 UTC",
        "cron": "55 23 * * *",
    },
]


def _load_config() -> dict:
    """Load configuration from config.yaml."""
    if not CONFIG_PATH.exists():
        return {"reporting": {"base_currency": "EUR"}, "owners": {"names": ""}}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _save_config(config: dict) -> None:
    """Save configuration to config.yaml."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.dump(config, default_flow_style=False, sort_keys=False, allow_unicode=True)
    write_atomic(CONFIG_PATH, text.encode("utf-8"))


def _load_scheduler_log() -> Dict[str, dict]:
    """Load scheduler run log from disk."""
    if not SCHEDULER_LOG_PATH.exists():
        return {}
    try:
        with open(SCHEDULER_LOG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return {}


def _record_job_run(job_name: str, status: str = "success") -> None:
    """Record a job run in the scheduler log."""
    log = _load_scheduler_log()
    log[job_name] = {
        "last_run": datetime.utcnow().isoformat(),
        "status": status,
    }
    SCHEDULER_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(SCHEDULER_LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)


def _next_run_from_cron(cron_expr: str, job_name: str) -> str:
    """Calculate next run time using fallback logic for known cron patterns.

    Args:
        cron_expr: Cron expression (e.g., "0 2 1 * *")
        job_name: Name of the job (for special handling like Automated Backup)

    Returns:
        ISO format datetime string (YYYY-MM-DD HH:MM) or "—" if unable to calculate
    """
    now = datetime.utcnow()

    # Monthly pattern: 1st of month at 02:00 UTC
    if cron_expr == "0 2 1 * *":
        next_month = 1 if now.month == 12 else now.month + 1
        next_year = now.year + 1 if now.month == 12 else now.year
        next_date = now.replace(
            year=next_year, month=next_month, day=1, hour=2, minute=0, second=0
        )
        return next_date.strftime("%Y-%m-%d %H:%M")

    # Daily pattern: 01:00 UTC
    if cron_expr == "0 1 * * *":
        next_date = now.replace(hour=1, minute=0, second=0)
        if next_date <= now:
            next_date += timedelta(days=1)
        return next_date.strftime("%Y-%m-%d %H:%M")

    # Every 4 hours pattern
    if cron_expr == "0 0-23/4 * * *":
        hours_24 = [0, 4, 8, 12, 16, 20]
        next_hour = next((h for h in hours_24 if h > now.hour), 0)
        should_roll_day = next_hour <= now.hour
        base_date = (now + timedelta(days=1)) if should_roll_day else now
        next_date = base_date.replace(hour=next_hour, minute=0, second=0)
        return next_date.strftime("%Y-%m-%d %H:%M")

    # Hourly 07:00-22:00 UTC pattern
    if cron_expr == "0 7-22 * * *":
        in_range = 7 <= now.hour <= 22
        next_date = (now + timedelta(hours=1)) if in_range else now
        next_date = next_date.replace(minute=0, second=0)
        if now.hour > 22:
            next_date += timedelta(days=1)
        return next_date.strftime("%Y-%m-%d %H:%M")

    # Automated Backup: uses configured time
    if job_name == "Automated Backup":
        config = _load_config()
        backup_time = config.get("backup", {}).get("time", "02:00")
        try:
            hour, minute = map(int, backup_time.split(":"))
            next_date = now.replace(hour=hour, minute=minute, second=0)
            if next_date <= now:
                next_date += timedelta(days=1)
            return next_date.strftime("%Y-%m-%d %H:%M")
        except (ValueError, AttributeError):
            pass

    return "—"


def _calculate_next_run(cron_expr: str, job_name: str) -> str:
    """Calculate next run time for a cron expression.

    Args:
        cron_expr: Cron expression (e.g., "0 2 1 * *")
        job_name: Name of the job (for special handling like Automated Backup)

    Returns:
        ISO format datetime string (YYYY-MM-DD HH:MM) or "—" if unable to calculate
    """
    # Special handling for Automated Backup which uses configured time
    if job_name == "Automated Backup":
        return _next_run_from_cron(cron_expr, job_name)

    try:
        from croniter import croniter  # pylint: disable=import-outside-toplevel
        base = datetime.utcnow()
        cron = croniter(cron_expr, base)
        next_time = cron.get_next(datetime)
        return next_time.strftime("%Y-%m-%d %H:%M")
    except ImportError:
        return _next_run_from_cron(cron_expr, job_name)
    except Exception:  # pylint: disable=broad-except
        return _next_run_from_cron(cron_expr, job_name)


def _get_scheduler_jobs() -> List[Dict]:
    """Get status of all scheduled jobs."""
    log = _load_scheduler_log()
    jobs = []

    for job_def in SCHEDULED_JOBS:
        job_name = job_def["name"]
        job_info = log.get(job_name, {})
        last_run = job_info.get("last_run")
        status = job_info.get("status", "pending")
        next_run = _calculate_next_run(job_def["cron"], job_name)

        jobs.append({
            "name": job_name,
            "schedule": job_def["schedule"],
            "last_run": last_run,
            "status": status,
            "next_run": next_run,
        })

    return jobs


def _user_from_form() -> Tuple[Optional[User], str]:
    """Parse and validate user form data.

    Returns:
        (User object or None, error_message)
    """
    user_name = request.form.get("user_name", "").strip()
    user_dob = request.form.get("user_dob", "").strip()
    user_retirement_age = request.form.get("user_retirement_age", "").strip()
    user_role = request.form.get("user_role", "").strip()

    error_msg = ""
    dob = None
    retirement_age = None

    # Validate required fields
    if not user_name:
        error_msg = "Name is required"
    elif not user_dob:
        error_msg = "Date of birth is required"
    elif not user_retirement_age:
        error_msg = "Retirement age is required"
    elif not user_role:
        error_msg = "Role is required"
    else:
        # Validate date of birth format
        try:
            dob = date.fromisoformat(user_dob)
        except ValueError:
            error_msg = "Invalid date of birth. Use YYYY-MM-DD format"

    if not error_msg:
        # Validate retirement age format
        try:
            retirement_age = int(user_retirement_age)
        except ValueError:
            error_msg = "Retirement age must be a number"

    if error_msg:
        return None, error_msg

    try:
        details = optional_fields.load(USER_FIELDS, request.form)
    except ValueError as exc:
        return None, str(exc)

    # Create user and validate
    user = User(
        name=user_name,
        date_of_birth=dob,
        retirement_age=retirement_age,
        role=user_role,
        **details,
    )
    is_valid, error_msg = user.validate()
    return (user, "") if is_valid else (None, error_msg)


def _create_backup() -> Tuple[bool, str, Optional[str]]:
    """Create a backup of all data and cache.

    Returns:
        (success, message, filename)
    """
    try:
        BACKUP_PATH.mkdir(parents=True, exist_ok=True)

        # Create backup with timestamp
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"backup_{timestamp}.zip"
        filepath = BACKUP_PATH / filename

        write_atomic(filepath, create_backup_zip().getvalue())  # owner-only

        # Prune old backups to stay within limit
        max_backups = _get_max_backups()
        _prune_backups(max_backups)

        return True, f"Backup created: {filename}", filename

    except Exception as e:  # pylint: disable=broad-except
        return False, f"Backup failed: {str(e)}", None


def _get_backups() -> List[Dict[str, str]]:
    """List all backups sorted by newest first."""
    if not BACKUP_PATH.exists():
        return []

    backups = []
    for backup_file in sorted(BACKUP_PATH.glob("backup_*.zip"), reverse=True):
        stat = backup_file.stat()
        size_bytes = stat.st_size
        if size_bytes < 1024:
            size_str = f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            size_str = f"{size_bytes / 1024:.1f} KB"
        else:
            size_str = f"{size_bytes / (1024 * 1024):.1f} MB"
        backups.append({
            "filename": backup_file.name,
            "size": size_str,
            "created": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })

    return backups


def _get_backup_time() -> str:
    """Get configured backup time from config."""
    config = _load_config()
    return config.get("backup", {}).get("time", "02:00")


def _get_max_backups() -> int:
    """Get configured maximum number of backups to keep."""
    config = _load_config()
    try:
        max_backups = config.get("backup", {}).get("max_count", DEFAULT_MAX_BACKUPS)
        return max(1, int(max_backups))  # Ensure at least 1
    except (ValueError, TypeError):
        return DEFAULT_MAX_BACKUPS


def _prune_backups(max_count: int) -> None:
    """Delete old backups keeping only the most recent max_count backups."""
    if not BACKUP_PATH.exists():
        return

    backups = sorted(
        BACKUP_PATH.glob("backup_*.zip"),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )

    # Delete backups beyond the limit
    for backup_file in backups[max_count:]:
        try:
            backup_file.unlink()
            LOG.info("Deleted old backup: %s", backup_file.name)
        except OSError as e:
            LOG.error("Failed to delete backup %s: %s", backup_file.name, e)


def _get_orphaned_owners() -> List[str]:
    """Return owners who have records but are not configured."""
    return sorted(owners_with_records() - set(get_owner_order()))


def _build_settings_context(config: dict, **overrides) -> dict:
    """Build the common template context shared by all /settings renders."""
    context = {
        "base_currency": config.get("reporting", {}).get("base_currency", "EUR"),
        "owner_list": get_owner_order(),
        "income_tax_percentage": get_income_tax_percentage(),
        "capital_gains_tax_percentage": get_capital_gains_tax_percentage(),
        "deemed_disposal_tax_percentage": get_deemed_disposal_tax_percentage(),
        "inflation_percentage": get_inflation_percentage(),
        "pension_target_age": get_pension_target_age(),
        "dirt_tax_percentage": get_dirt_tax_percentage(),
        "currencies": VALID_CURRENCIES,
        "scheduler_jobs": _get_scheduler_jobs(),
        "backup_time": _get_backup_time(),
        "backup_max_count": _get_max_backups(),
        "backups": _get_backups(),
        "users": UserStore().load_all(),
        "orphaned_owners": _get_orphaned_owners(),
    }
    context.update(overrides)
    return context


def _apply_settings_form(config: dict, form) -> Optional[str]:
    """Copy the submitted settings into config, leaving everything else as it was.

    The page has separate forms for configuration and for the backup schedule,
    so only the fields present in the submission are changed.

    Returns an error message, or None if the config can be saved.
    """
    reporting = dict(config.get("reporting") or {})
    backup = dict(config.get("backup") or {})

    if "base_currency" in form:
        base_ccy = form["base_currency"].strip().upper()
        if base_ccy not in VALID_CURRENCIES:
            return f"Invalid base currency. Must be one of: {', '.join(VALID_CURRENCIES)}"
        reporting["base_currency"] = base_ccy

    for field in _PERCENTAGE_FIELDS:
        if field not in form:
            continue
        try:
            value = float(form[field])
        except ValueError:
            return "Rates and ages must be numbers."
        if not 0.0 <= value <= 100.0:
            return "Rates and ages must be between 0 and 100."
        reporting[field] = value

    if "backup_time" in form:
        try:
            datetime.strptime(form["backup_time"].strip(), "%H:%M")
        except ValueError:
            return "Backup time must be in HH:MM form."
        backup["time"] = form["backup_time"].strip()
    if "backup_max_count" in form:
        try:
            backup["max_count"] = max(1, int(form["backup_max_count"]))
        except ValueError:
            return "Maximum backups must be a whole number."

    config["reporting"] = reporting
    config["backup"] = backup
    return None


@settings_bp.route("/settings", methods=["GET", "POST"])
def index() -> str:
    """Display and handle settings updates."""
    config = _load_config()

    if request.method == "POST":
        error = _apply_settings_form(config, request.form)
        if error:
            flash(error, "error")
        else:
            _save_config(config)
            flash("Settings saved successfully.", "success")
        return redirect(url_for("settings.index"))

    return render_template("settings.html", **_build_settings_context(config))


@settings_bp.route("/settings/export", methods=["GET"])
def export_data() -> tuple:
    """Export all data as a ZIP file."""
    include_cache = request.args.get("cache", "true").lower() == "true"
    zip_buffer = create_export_zip(include_cache=include_cache)

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    filename = f"MyMoneyManager_Export_{timestamp}.zip"

    return send_file(
        zip_buffer,
        mimetype="application/zip",
        as_attachment=True,
        download_name=filename,
    )


@settings_bp.route("/settings/import", methods=["POST"])
def import_data() -> str:  # pylint: disable=too-many-return-statements
    """Import data from uploaded ZIP file."""
    if "import_file" not in request.files:
        flash("No file selected for import", "error")
        return redirect(url_for("settings.index"))

    file = request.files["import_file"]
    if file.filename == "":
        flash("No file selected for import", "error")
        return redirect(url_for("settings.index"))

    if not file.filename.endswith(".zip"):
        flash("File must be a ZIP file (.zip)", "error")
        return redirect(url_for("settings.index"))

    try:
        # Read file into BytesIO
        file_stream = io.BytesIO(file.read())

        # Validate ZIP structure
        is_valid, error_msg, structure = validate_import_zip(file_stream)
        if not is_valid:
            flash(f"Import validation failed: {error_msg}", "error")
            return redirect(url_for("settings.index"))

        # Check if file has any valid content
        if not structure["config"] and not structure["data"] and not structure["cache"]:
            flash("ZIP file contains no recognized data files", "error")
            return redirect(url_for("settings.index"))

        # Ask user about cache import via query parameter
        import_cache = request.form.get("import_cache", "false") == "true"

        # Perform import
        file_stream.seek(0)
        success, message = import_from_zip(file_stream, import_cache=import_cache)

        if success:
            flash(
                f"Data imported successfully. {len(structure['config']) + len(structure['data'])} "
                f"file(s) restored.",
                "success",
            )
        else:
            flash(f"Import error: {message}", "error")

        return redirect(url_for("settings.index"))

    except Exception as e:  # pylint: disable=broad-except
        flash(f"Import failed: {str(e)}", "error")
        return redirect(url_for("settings.index"))


@settings_bp.route("/settings/backup/create", methods=["POST"])
def create_backup_manual() -> str:
    """Create a manual backup."""
    success, message, _filename = _create_backup()
    if success:
        flash(message, "success")
    else:
        flash(message, "error")
    return redirect(url_for("settings.index"))


@settings_bp.route("/settings/backup/download/<filename>", methods=["GET"])
def download_backup(filename: str) -> tuple:
    """Download a backup file."""
    backup_file = BACKUP_PATH / filename

    if not backup_file.exists() or not filename.startswith("backup_"):
        flash("Backup file not found", "error")
        return redirect(url_for("settings.index"))

    return send_file(
        backup_file.resolve(),
        mimetype="application/zip",
        as_attachment=True,
        download_name=filename,
    )


@settings_bp.route("/settings/backup/delete/<filename>", methods=["POST"])
def delete_backup(filename: str) -> str:
    """Delete a backup file."""
    backup_file = BACKUP_PATH / filename

    if not backup_file.exists() or not filename.startswith("backup_"):
        flash("Backup file not found", "error")
        return redirect(url_for("settings.index"))

    try:
        backup_file.unlink()
        flash(f"Backup deleted: {filename}", "success")
    except OSError as e:
        flash(f"Error deleting backup: {str(e)}", "error")

    return redirect(url_for("settings.index"))


@settings_bp.route("/settings/users", methods=["POST"])
def create_user() -> str:
    """Create a new user from form data."""
    user, error_msg = _user_from_form()
    if error_msg:
        flash(error_msg, "error")
        return redirect(url_for("settings.index"))

    user_store = UserStore()

    # Check if user already exists
    existing_user = user_store.get(user.name)
    if existing_user:
        flash(f"User '{user.name}' already exists", "error")
        return redirect(url_for("settings.index"))

    try:
        user_store.upsert(user)
        flash(f"User '{user.name}' created successfully", "success")
    except Exception as e:  # pylint: disable=broad-except
        LOG.error("Failed to create user: %s", e)
        flash(f"Failed to create user: {str(e)}", "error")

    return redirect(url_for("settings.index"))


@settings_bp.route("/settings/users/<name>/edit", methods=["POST"])
def edit_user(name: str) -> str:
    """Update an existing user."""
    user_store = UserStore()

    # Check if user exists
    existing_user = user_store.get(name)
    if not existing_user:
        flash(f"User '{name}' not found", "error")
        return redirect(url_for("settings.index"))

    user, error_msg = _user_from_form()
    if error_msg:
        flash(error_msg, "error")
        return redirect(url_for("settings.index"))

    try:
        if user.name.lower() != name.lower():
            user_store.rename(name, user)
        else:
            user_store.upsert(user)
        flash(f"User '{user.name}' updated successfully", "success")
    except Exception as e:  # pylint: disable=broad-except
        LOG.error("Failed to update user: %s", e)
        flash(f"Failed to update user: {str(e)}", "error")

    return redirect(url_for("settings.index"))


@settings_bp.route("/settings/users/<name>/delete", methods=["POST"])
def delete_user(name: str) -> str:
    """Delete a user."""
    user_store = UserStore()

    # Check if user exists
    existing_user = user_store.get(name)
    if not existing_user:
        flash(f"User '{name}' not found", "error")
        return redirect(url_for("settings.index"))

    # Prevent deletion of last user
    all_users = user_store.load_all()
    if len(all_users) <= 1:
        flash("Cannot delete the last user", "error")
        return redirect(url_for("settings.index"))

    try:
        user_store.delete(name)
        flash(f"User '{name}' deleted successfully", "success")
    except Exception as e:  # pylint: disable=broad-except
        LOG.error("Failed to delete user: %s", e)
        flash(f"Failed to delete user: {str(e)}", "error")

    return redirect(url_for("settings.index"))


@settings_bp.route("/settings/owners/<name>/import", methods=["POST"])
def import_owner(name: str) -> str:
    """Import an orphaned owner (add to config)."""
    config = _load_config()
    configured_owners = get_owner_order()

    # Check if owner already configured
    if name in configured_owners:
        flash(f"Owner '{name}' is already configured", "info")
        return redirect(url_for("settings.index"))

    try:
        # Add owner to config
        owner_names_str = config.get("owners", {}).get("names", "")
        owner_list = [o.strip() for o in owner_names_str.split(";") if o.strip()]
        if name not in owner_list:
            owner_list.append(name)
            config.setdefault("owners", {})["names"] = ";".join(owner_list)
            _save_config(config)
            flash(f"Owner '{name}' imported successfully", "success")
        else:
            flash(f"Owner '{name}' is already in configuration", "info")
    except Exception as e:  # pylint: disable=broad-except
        LOG.error("Failed to import owner: %s", e)
        flash(f"Failed to import owner: {str(e)}", "error")

    return redirect(url_for("settings.index"))


@settings_bp.route("/settings/owners/<name>/delete", methods=["POST"])
def delete_owner(name: str) -> str:
    """Delete an orphaned owner's records."""
    try:
        delete_owner_records(name)
        flash(f"Owner '{name}' and associated data deleted successfully", "success")
    except Exception as e:  # pylint: disable=broad-except
        LOG.error("Failed to delete owner: %s", e)
        flash(f"Failed to delete owner: {str(e)}", "error")

    return redirect(url_for("settings.index"))


@settings_bp.route("/settings/run-job", methods=["POST"])
def run_job_now() -> str:
    """Manually trigger a scheduled job to run immediately."""
    job_name = request.form.get("job_name", "").strip()

    if not job_name:
        flash("No job specified", "error")
        return redirect(url_for("settings.index"))

    try:
        # Import job functions here to avoid circular dependencies
        from app_scheduler import (  # pylint: disable=import-outside-toplevel
            run_price_update,
            run_hourly_price_update,
            run_net_worth_snapshot,
            run_net_worth_cache_update,
            run_automated_backup,
        )

        jobs = {
            "Monthly Price Update": run_price_update,
            "Hourly Price Update": run_hourly_price_update,
            "Net Worth Snapshot": run_net_worth_snapshot,
            "Net Worth Cache Update": run_net_worth_cache_update,
            "Automated Backup": run_automated_backup,
        }

        if job_name not in jobs:
            flash(f"Unknown job: {job_name}", "error")
            return redirect(url_for("settings.index"))

        # Run the job
        job_func = jobs[job_name]
        job_func()

        flash(f"✓ {job_name} executed successfully", "success")

    except Exception as e:  # pylint: disable=broad-except
        LOG.error("Failed to run job %s: %s", job_name, e, exc_info=True)
        flash(f"✗ {job_name} failed: {str(e)}", "error")

    return redirect(url_for("settings.index"))
