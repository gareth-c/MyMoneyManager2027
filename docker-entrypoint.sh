#!/bin/bash
set -e

echo "🚀 MyMoneyManager Docker Entrypoint"

# Records, settings and reports are private to the account that runs the app.
# The chmod covers files that earlier versions left open to everyone.
umask 077
chmod -R go-rwx data config reports || echo "⚠ Could not tighten some file permissions"

# Run data migrations
echo "📦 Running data migrations..."
python3 scripts/migrate_backfill_networth_timeseries.py

echo "✅ Migrations complete"
echo "🚀 Starting application..."

# Start the app
exec gunicorn --config gunicorn_config.py app_scheduler:app
