"""MyMoneyManager — Flask application with scheduled price updates."""

import json
import logging
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler  # pylint: disable=import-error
from flask import Flask

from mymoney import db
from web import create_app

logging.basicConfig(level=logging.INFO)
LOG = logging.getLogger(__name__)

# Global scheduler instance
_scheduler: Optional[BackgroundScheduler] = None


def run_price_update() -> None:
    """Run the monthly price history update job (called by scheduler)."""
    try:
        LOG.info("Starting scheduled monthly price history update at %s", datetime.now())
        # Import here to avoid circular dependencies
        from scripts.build_price_history import main as build_prices  # pylint: disable=import-outside-toplevel
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        build_prices()
        _record_job_run("Monthly Price Update", "success")
        LOG.info("Monthly price history update completed successfully")
    except Exception as e:  # pylint: disable=broad-except
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("Monthly Price Update", "error")
        LOG.error("Monthly price history update failed: %s", e, exc_info=True)


def run_hourly_price_update() -> None:
    """Run the hourly price history update job (7am-10pm). Called by scheduler."""
    try:
        LOG.info("Starting scheduled hourly price history update at %s", datetime.now())
        # Import here to avoid circular dependencies
        from scripts.build_price_history_daily import main as build_daily_prices  # pylint: disable=import-outside-toplevel
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        build_daily_prices()
        _record_job_run("Hourly Price Update", "success")
        LOG.info("Hourly price history update completed successfully")
    except Exception as e:  # pylint: disable=broad-except
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("Hourly Price Update", "error")
        LOG.error("Hourly price history update failed: %s", e, exc_info=True)


def run_net_worth_snapshot() -> None:
    """Run the net worth snapshot job (called by scheduler)."""
    try:
        LOG.info("Starting scheduled net worth snapshot at %s", datetime.now())
        # Net worth snapshots are now handled by the cache update job (every 4 hours)
        # This legacy function is kept for backward compatibility but doesn't do anything
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("Net Worth Snapshot", "success")
        LOG.info("Net worth snapshot completed (handled by cache update)")
    except Exception as e:  # pylint: disable=broad-except
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("Net Worth Snapshot", "error")
        LOG.error("Net worth snapshot failed: %s", e, exc_info=True)


def run_automated_backup() -> None:
    """Run the automated backup job (called by scheduler)."""
    try:
        LOG.info("Starting scheduled automated backup at %s", datetime.now())
        # Import here to avoid circular dependencies
        from web.routes.settings import _create_backup, _record_job_run  # pylint: disable=import-outside-toplevel
        success, message, _filename = _create_backup()
        if success:
            _record_job_run("Automated Backup", "success")
            LOG.info("Automated backup completed: %s", message)
        else:
            _record_job_run("Automated Backup", "error")
            LOG.error("Automated backup failed: %s", message)
    except Exception as e:  # pylint: disable=broad-except
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("Automated Backup", "error")
        LOG.error("Automated backup failed: %s", e, exc_info=True)


def run_fx_rate_update() -> None:
    """Run the FX rate cache update job (every 6 hours). Called by scheduler."""
    try:
        LOG.info("Starting scheduled FX rate cache update at %s", datetime.now())
        # Import here to avoid circular dependencies
        from scripts.build_fx_rate_cache import main as build_fx_rates  # pylint: disable=import-outside-toplevel
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        build_fx_rates()
        _record_job_run("FX Rate Cache Update", "success")
        LOG.info("FX rate cache update completed successfully")
    except Exception as e:  # pylint: disable=broad-except
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("FX Rate Cache Update", "error")
        LOG.error("FX rate cache update failed: %s", e, exc_info=True)


def run_net_worth_cache_update() -> None:  # pylint: disable=too-many-locals
    """Run the net worth cache update job (every 4 hours). Store snapshots for trend analysis."""
    try:
        LOG.info("Starting scheduled net worth cache update at %s", datetime.now())
        # Import here to avoid circular dependencies
        from mymoney.app_config import get_base_currency, get_owner_order  # pylint: disable=import-outside-toplevel
        from mymoney.cash_store import CashStore  # pylint: disable=import-outside-toplevel
        from mymoney.data_store import DataStore  # pylint: disable=import-outside-toplevel
        from mymoney.pension_store import PensionStore  # pylint: disable=import-outside-toplevel
        from mymoney.property_store import PropertyStore  # pylint: disable=import-outside-toplevel
        from web.routes.main import _compute_net_worth_live  # pylint: disable=import-outside-toplevel
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel

        # Load all data and compute net worth
        all_assets = DataStore().load_all()
        data_sources = {
            "assets": [a for a in all_assets if a.asset_type in ("S", "E")],
            "cash": CashStore().load_all(),
            "properties": PropertyStore().load_all(),
            "pensions": PensionStore().load_all(),
            "granted_rsus": [a for a in all_assets if a.asset_type == "R"],
        }
        net_worth_data = _compute_net_worth_live(
            data_sources, get_base_currency(), get_owner_order()
        )

        # Save to cache file with snapshot history for trend analysis
        cache_path = Path("data/cache/net_worth.json")
        cache_path.parent.mkdir(parents=True, exist_ok=True)

        # Load existing cache to preserve snapshots
        existing_cache = {"snapshots": [], "current": {}}
        if cache_path.exists():
            try:
                with open(cache_path, encoding="utf-8") as f:
                    existing_cache = json.load(f)
            except (json.JSONDecodeError, IOError):
                LOG.warning("Could not load existing cache, starting fresh")
                existing_cache = {"snapshots": [], "current": {}}

        # Create new snapshot
        new_snapshot = {
            "timestamp": datetime.now().isoformat(),
            "data": {
                owner: {k: str(v) for k, v in vals.items()}
                for owner, vals in net_worth_data.items()
            }
        }

        # Maintain snapshots: add new one, keep last 10 days
        snapshots = existing_cache.get("snapshots", [])
        snapshots.append(new_snapshot)

        # Remove snapshots older than 10 days
        cutoff_date = datetime.now() - timedelta(days=10)
        snapshots = [
            snap for snap in snapshots
            if datetime.fromisoformat(snap["timestamp"]) > cutoff_date
        ]

        # Write updated cache (atomic: unique temp file → rename avoids race conditions)
        fd, tmp_name = tempfile.mkstemp(dir=cache_path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"snapshots": snapshots, "current": new_snapshot}, f, indent=2)
            Path(tmp_name).replace(cache_path)
        except Exception:
            os.unlink(tmp_name)
            raise

        _record_job_run("Net Worth Cache Update", "success")
        LOG.info("Net worth cache updated successfully with %d snapshots", len(snapshots))
    except Exception as e:  # pylint: disable=broad-except
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("Net Worth Cache Update", "error")
        LOG.error("Net worth cache update failed: %s", e, exc_info=True)


def run_record_daily_net_worth() -> None:
    """Record highest net worth for each owner at end of day."""
    try:
        LOG.info("Recording daily net worth highs at %s", datetime.now())
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel

        cache_path = Path("data/cache/net_worth.json")
        if not cache_path.exists():
            LOG.warning("Net worth cache not found")
            return

        with open(cache_path, "r", encoding="utf-8") as f:
            cache_data = json.load(f)

        net_worth_data = cache_data.get("current", {}).get("data", {})
        if not net_worth_data:
            return

        # Load or create networth_over_time.json
        timeseries_path = Path("data/cache/networth_over_time.json")
        timeseries_data = {}
        if timeseries_path.exists():
            with open(timeseries_path, "r", encoding="utf-8") as f:
                timeseries_data = json.load(f)

        today = datetime.now().strftime("%Y-%m-%d")
        if today not in timeseries_data:
            timeseries_data[today] = {}

        # Record each owner's net worth
        for owner, vals in net_worth_data.items():
            total = float(vals.get("total", 0))
            if owner not in timeseries_data[today]:
                timeseries_data[today][owner] = total
            else:
                # Keep highest value for the day
                timeseries_data[today][owner] = max(
                    timeseries_data[today][owner], total
                )

        # Record "All" (combined) net worth
        all_total = sum(float(v.get("total", 0)) for v in net_worth_data.values())
        if "All" not in timeseries_data[today]:
            timeseries_data[today]["All"] = all_total
        else:
            timeseries_data[today]["All"] = max(timeseries_data[today]["All"], all_total)

        # Write atomically (unique temp file avoids race conditions)
        fd, tmp_name = tempfile.mkstemp(dir=timeseries_path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(timeseries_data, f, indent=2)
            Path(tmp_name).replace(timeseries_path)
        except Exception:
            os.unlink(tmp_name)
            raise

        _record_job_run("Daily Net Worth Recording", "success")
        LOG.info("Daily net worth recorded successfully")
    except Exception as e:  # pylint: disable=broad-except
        from web.routes.settings import _record_job_run  # pylint: disable=import-outside-toplevel
        _record_job_run("Daily Net Worth Recording", "error")
        LOG.error("Daily net worth recording failed: %s", e, exc_info=True)


def _get_backup_schedule() -> tuple:
    """Parse backup time from config and return (hour, minute).

    Returns:
        (hour, minute) tuple for cron scheduling
    """
    try:
        import yaml  # pylint: disable=import-outside-toplevel

        config_path = Path("config/config.yaml")
        if not config_path.exists():
            return (2, 0)  # Default 02:00

        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}

        backup_time = config.get("backup", {}).get("time", "02:00")
        hour, minute = map(int, backup_time.split(":"))
        return (hour, minute)
    except Exception:  # pylint: disable=broad-except
        return (2, 0)  # Default to 02:00 on error


def _check_and_run_overdue_jobs() -> None:
    """Check if any scheduled jobs are >12 hours overdue and catch up.

    If any job hasn't run in >12 hours, execute ALL scheduled jobs to ensure
    the system is fully synchronized. This prevents gaps in data collection
    when the scheduler is down for extended periods.
    """
    if db.needs_migration():
        return
    try:
        scheduler_log_path = Path("data/logs/scheduler_log.json")
        if not scheduler_log_path.exists():
            LOG.info("No scheduler log found, skipping overdue job check")
            return

        with open(scheduler_log_path, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if not content:
                LOG.info("Scheduler log is empty, skipping overdue job check")
                return
            log = json.loads(content)

        now = datetime.utcnow()
        overdue_threshold = timedelta(hours=12)

        # Define job mapping
        job_mapping = {
            "Monthly Price Update": run_price_update,
            "Hourly Price Update": run_hourly_price_update,
            "Net Worth Snapshot": run_net_worth_snapshot,
            "Automated Backup": run_automated_backup,
            "Net Worth Cache Update": run_net_worth_cache_update,
            "Daily Net Worth Recording": run_record_daily_net_worth,
        }

        # Check if ANY job is overdue
        overdue_jobs = []
        for job_name in job_mapping:
            if job_name not in log:
                LOG.debug("Job '%s' has never run, checking on startup", job_name)
                overdue_jobs.append(job_name)
                continue

            last_run_str = log[job_name].get("last_run")
            if not last_run_str:
                LOG.debug("Job '%s' has no last_run timestamp, treating as overdue", job_name)
                overdue_jobs.append(job_name)
                continue

            try:
                last_run = datetime.fromisoformat(last_run_str)
                time_since_run = now - last_run
                if time_since_run > overdue_threshold:
                    LOG.info(
                        "Job '%s' is overdue (last ran %s ago)",
                        job_name,
                        time_since_run
                    )
                    overdue_jobs.append(job_name)
            except ValueError:
                LOG.warning("Invalid timestamp for job '%s': %s, treating as overdue",
                           job_name, last_run_str)
                overdue_jobs.append(job_name)

        # If any job is overdue, run all jobs to catch up
        if overdue_jobs:
            LOG.info(
                "Found %d overdue jobs (threshold: >12 hours). "
                "Running all scheduled jobs to catch up. Overdue: %s",
                len(overdue_jobs),
                ", ".join(overdue_jobs)
            )
            for job_name, job_func in job_mapping.items():
                try:
                    LOG.info("Executing catch-up job: %s", job_name)
                    job_func()
                except Exception as e:  # pylint: disable=broad-except
                    LOG.error("Catch-up job '%s' failed: %s", job_name, e, exc_info=True)
        else:
            LOG.debug("All scheduled jobs are current (within 12-hour threshold)")

    except Exception as e:  # pylint: disable=broad-except
        LOG.error("Error checking overdue jobs: %s", e, exc_info=True)


def create_app_with_scheduler() -> Flask:
    """Create Flask app and start the background scheduler."""
    flask_app = create_app()

    # Check and run any overdue jobs on startup
    LOG.info("Checking for overdue scheduled jobs...")
    _check_and_run_overdue_jobs()

    @flask_app.before_request
    def start_scheduler() -> None:
        """Initialize scheduler if not already running."""
        global _scheduler  # pylint: disable=global-statement
        if _scheduler is None and not db.needs_migration():
            _scheduler = BackgroundScheduler()
            # Run monthly price update on the 1st at 2:00 AM UTC
            _scheduler.add_job(run_price_update, 'cron', day=1, hour=2, minute=0)
            # Run net worth snapshot at 01:00 UTC daily
            _scheduler.add_job(run_net_worth_snapshot, 'cron', hour=1, minute=0)
            # Run automated backup at configured time daily
            backup_hour, backup_minute = _get_backup_schedule()
            _scheduler.add_job(run_automated_backup, 'cron', hour=backup_hour, minute=backup_minute)
            # Run FX rate cache update every 6 hours (01:00, 07:00, 13:00, 19:00 UTC)
            _scheduler.add_job(run_fx_rate_update, 'cron', hour='1-23/6', minute=0)
            # Run net worth cache update every 4 hours
            _scheduler.add_job(run_net_worth_cache_update, 'cron', hour='0-23/4',
                               minute=0)
            # Run hourly price update from 7am to 10pm UTC
            _scheduler.add_job(run_hourly_price_update, 'cron', hour='7-22', minute=0)
            # Record daily net worth highs at 23:55 UTC (before end of day)
            _scheduler.add_job(run_record_daily_net_worth, 'cron', hour=23, minute=55)
            _scheduler.start()
            LOG.info(
                "Background scheduler started: monthly updates at 2:00 AM UTC, "
                "hourly updates 7am-10pm UTC, "
                "net worth snapshots at 01:00 UTC, "
                "FX rate cache updates every 6 hours (01:00, 07:00, 13:00, 19:00 UTC), "
                "net worth cache updates every 4 hours, "
                "daily net worth recording at 23:55 UTC, "
                "automated backups at %02d:%02d UTC",
                backup_hour,
                backup_minute,
            )

    return flask_app


# Create app with scheduler (used by both development and production)
app = create_app_with_scheduler()

if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="0.0.0.0", port=5001, debug=debug)
