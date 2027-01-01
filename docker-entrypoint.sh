#!/bin/bash
set -e

echo "🚀 MyMoneyManager Docker Entrypoint"

# Run data migrations
echo "📦 Running data migrations..."
python3 /app/scripts/migrate_backfill_networth_timeseries.py

echo "✅ Migrations complete"
echo "🚀 Starting application..."

# Start the app
exec gunicorn --config gunicorn_config.py app_scheduler:app
