# MyMoneyManager — project guide

Self-hosted household portfolio tracker: Flask web app, run with Docker.
The app is web only: do not add an API. User documentation is `docs/README.md`.

This repository is public. Never commit real data, names, addresses, account numbers, keys or
anything from `data/`, `config/config.yaml` or `.env`. Use made-up examples.

## Rules
- Pylint 10.00/10 for `mymoney/` and `web/` (line length 100, docstrings, at most 15 locals and
  5 positional arguments, modules under 1000 lines).
- `Decimal` for all money. `float` only for drawing geometry.
- Before any push, check `docs/README.md` against the commits and keep `docs/README.html` matching.
- A `CHANGELOG.md` entry in the same commit as anything a user would notice.
- Small commits. Never push unless asked.

## Layout
- `app.py`, `app_scheduler.py` — entry points; the scheduler wraps the app in production
- `mymoney/` — models, stores, prices, calculations
- `web/routes/`, `web/templates/` — pages, Jinja templates
- `scripts/` — price and exchange rate jobs, net worth history backfill

## Current work
Version 3 moves storage from CSV files to SQLite: see `docs/V3-MIGRATION.md`.
