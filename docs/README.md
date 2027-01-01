# MyMoneyManager

A self-hosted portfolio tracker for a household: stocks, ETFs, cash savings, property, pensions and RSU grants. It runs as a Docker container with a web dashboard.

Release notes are in [CHANGELOG.md](../CHANGELOG.md), and in the app under **What’s new**.

## Contents

- [What it does](#what-it-does)
- [Screenshots](#screenshots)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Using the app](#using-the-app)
- [Reports](#reports)
- [Data and backups](#data-and-backups)
- [Scheduled tasks](#scheduled-tasks)
- [Exchange codes](#exchange-codes)
- [Development](#development)
- [Known limitations](#known-limitations)
- [Licence](#licence)

## What it does

- **Investments:** every purchase lot of stocks, ETFs and vested RSUs, with value today, gain or loss and value after tax
- **Cash:** balances by institution, with projected interest before and after DIRT
- **Property:** purchase price against current value, split equally between joint owners
- **Pensions:** pot values and yearly contributions, projected to retirement at 5% a year
- **Future RSUs:** unvested grants with a vesting timeline, left out of net worth
- **Net worth:** per person and for the household, in EUR, USD or GBP, with 60 days of history
- **Works on a phone:** lists become cards and the menu opens from a button

## Screenshots

The people, companies and figures in these pictures are made up.

![Dashboard: household net worth, its history and what it is made of](screenshots/dashboard.jpg)

*Dashboard: household net worth, its history and what it is made of*

![Stocks and RSUs: each symbol with its 12-month price, value and gain](screenshots/stocks.jpg)

*Stocks and RSUs: each symbol with its 12-month price, value and gain*

![Portfolio heatmap: each person's holdings sized by value](screenshots/heatmap.jpg)

*Portfolio heatmap: each person's holdings sized by value*

![Migrate to v3: shown once when version 2 data is found](screenshots/migrate.jpg)

*Migrate to v3: shown once when version 2 data is found*

## Getting started

### Option 1: the published image

Create two folders for your data and settings, and copy [`config/config.yaml.example`](../config/config.yaml.example) into the settings folder as `config.yaml`. Then create `docker-compose.yml`:

```yaml
services:
  mymoneymanager:
    image: ghcr.io/gareth-c/mymoneymanager2027:latest
    container_name: mymoneymanager
    ports:
      - "5051:5051"
    volumes:
      - /your/storage/mymoneymanager/data:/app/data
      - /your/storage/mymoneymanager/config:/app/config
      - /your/storage/mymoneymanager/reports:/app/reports
    environment:
      FLASK_SECRET_KEY: "replace-with-a-long-random-string"
    restart: unless-stopped
```

The `reports` volume keeps saved estate reports when the container is replaced.

```bash
docker compose up -d
```

Open http://localhost:5051. To update:

```bash
docker compose pull
```

```bash
docker compose up -d
```

### Option 2: build from source

```bash
git clone https://github.com/gareth-c/MyMoneyManager2027.git
```

```bash
cd MyMoneyManager2027
```

```bash
cp config/config.yaml.example config/config.yaml
```

```bash
echo "FLASK_SECRET_KEY=$(openssl rand -hex 32)" > .env
```

```bash
docker compose up -d --build
```

Compose refuses to start without `FLASK_SECRET_KEY`. Keep `.env` out of version control.

To update, run `git pull` and then `docker compose up -d --build`.

### Upgrading from version 2

Version 3 keeps records in a database, `data/mymoney.db`, instead of CSV files. Take a copy of your data and settings folders, then start version 3. When it finds version 2 data, every page leads to **Migrate to v3** (after sign-in), and scheduled tasks wait.

Starting the migration copies everything in `data/` to `data/backups/pre_v3_<date>/`, imports your records, and checks row counts, every value and the totals per owner. If a row cannot be read, or anything differs, nothing is migrated and the page names the file and line to fix. Older files still gain the ID and ISIN columns version 2 added for itself. Otherwise the CSV files are left as they were, and are no longer used.

If `granted-rsus.csv` still holds rows, start a recent version 2 release first so that it moves them.

### Going back to version 2

1. In version 3, download **Settings → Data → Export**, so changes made since the upgrade are not lost.
2. Stop the app, and copy the files in the ZIP's `data/` folder over those in your data folder.
3. Move `mymoney.db` out of the data folder. Left there, a later upgrade would use it and ignore what you entered in version 2.
4. Start the version 2 image.

### Later upgrades

Take a backup first. Changes to the database layout are applied when the app starts.

## Configuration

Settings live in `config/config.yaml`, which holds your password hash and must never be committed. Most of them can be changed under **Settings** in the app.

```yaml
authentication:
  enabled: true              # ask for a password
  password_hash: null        # set on first visit

backup:
  time: "02:00"              # daily, UTC
  max_count: 10              # backups to keep

reporting:
  base_currency: EUR         # EUR, USD or GBP
  income_tax_percentage: 52.0
  capital_gains_tax_percentage: 20.0
  deemed_disposal_tax_percentage: 38.0
  dirt_tax_percentage: 33.0  # tax on savings interest
  inflation_percentage: 2.0  # used by the pension report
  pension_target_age: 90     # the age a pension should last to
```

A change to the backup time takes effect after a restart.

### Sign-in

With `authentication.enabled: true`, the first visit asks you to set a password. Only its hash is stored. If the app is reachable from outside your network, serve it over HTTPS.

### People

Add people under **Settings → Users** with a name, date of birth, retirement age and role (Parent or Child). Retirement dates are worked out from these. They are saved in the database.

Each person can also have a tax residence, marginal tax rate, salary, employer, risk tolerance and trading window. All are optional and are used by the AI export review. The older `owners` section of `config.yaml` is only read when there are no users.

If records belong to someone who is not a user, **Settings → Orphaned owners** appears, where you can import that person or delete their data.

## Using the app

Each section has its own page: Stocks, ETFs, Cash, Properties, Pensions and Future RSUs. Lists show each person's total and share of the household. The Cash, Properties, Pensions and Future RSU pages open with today's total and what has changed or will: a year of interest, the gain since purchase or grant, and a year of pension payments and growth.

- **Add** a record with the button at the top of a list. A panel opens beside it.
- **Edit or delete** by clicking a row.
- **Details** for investments, pensions and RSU grants show charts and projections.
- **Vesting:** open a future grant and mark it as vested to move it to your investments.
- **Optional details:** pensions can record type, equity, bond and cash split, funds and employer contribution; properties their use, mortgage, rental income and valuation; cash accounts their country, withholding tax and deposit guarantee.
- **ISIN:** optional on an investment. For ETFs it lets the Portfolio analyser look up countries and sectors.

## Reports

| Report | What it shows |
|---|---|
| Dashboard | Net worth, breakdown by type and by person, top gainers, 60-day history, and a red warning listing missing optional details |
| Portfolio heatmap | Holdings sized by value, filtered by person and type, with or without future RSUs |
| 6% pension rule | What 6% a year would pay, how long each pot lasts with inflation, and whether it reaches the target age |
| Deemed disposal | ETF lots by the date Irish deemed disposal tax falls due, 7½ years after purchase |
| Financial advisor summary | Each person's holdings in tables, to share with an advisor |
| Recent performance | Week-by-week market gains over 1, 4, 8 or 12 weeks, with purchases shown separately |
| Year-on-year growth | What was bought and what the market did each year, for the household or one person |
| Portfolio analyser | Sectors, countries and platforms, and symbols held by more than one person |
| AI export review | Your figures as Markdown to paste into an AI assistant, with recognised account numbers removed |
| Partner estate report | A printable list of every account and asset for a partner or next of kin |

### AI export review

Builds a Markdown summary of the household to copy or download into an AI assistant. A warning lists missing details with a link to each, and a form on the page takes account wrappers, yearly spend, goals, earmarked cash and other liabilities. A property mortgage counts as a liability in this export, not on the dashboard. Account numbers it recognises are removed, but read the text before sharing it: it includes names, ages and amounts.

Projections assume 5% growth a year. They are estimates, not financial advice.

## Data and backups

Everything is stored in files on your own machine.

| File | Holds |
|---|---|
| `data/mymoney.db` | Investment lots, cash accounts, properties, pensions, RSU grants, people and AI export review answers, in an SQLite database |
| `config/config.yaml` | Settings and the password hash |
| `data/cache/` | Prices, exchange rates and net worth history |
| `data/backups/` | Backup ZIP files, and the copy taken before migrating |

Do not copy `mymoney.db` by itself while the app runs: recent changes may be in the files beside it. Use a backup, which includes them. Files in `data/`, `config/` and `reports/` are readable only by the account that runs the app, so under Docker you may need `sudo` to read them on the host.

- **Backups** run daily and can be made on demand under **Settings → Backups**. Each holds a copy of the database, your settings and the caches.
- **Export**, under **Settings → Data**, produces your records as CSV files in version 2's layout, to read or edit elsewhere.
- **Import**, also under **Settings → Data**, takes a backup, an export or a version 2 ZIP. A backup replaces every record; CSV files replace only the kinds the ZIP contains. Every row is checked first, and nothing changes if any cannot be read. A ZIP holding any other file is refused.
- A backup or export holds `config.yaml`, including the password hash, and importing it replaces your settings.
- The net worth history lives in `data/cache/`. To move to another machine, import a backup and tick the option to import cached prices and snapshots.

## Scheduled tasks

Times are UTC. **Settings → Scheduled tasks** shows the last runs and lets you run a task now.

| Task | When |
|---|---|
| Hourly price update | Every hour, 07:00 to 22:00 |
| Monthly price update | 1st of the month, 02:00 |
| Exchange rate update | Every 6 hours, from 01:00 |
| Net worth cache update | Every 4 hours |
| Net worth snapshot | Daily, 01:00 |
| Daily net worth recording | Daily, 23:55 |
| Automated backup | Daily, at your backup time |

If a task is more than 12 hours overdue when the app starts, the tasks are run again to catch up.

## Exchange codes

| Code | Market | Yahoo suffix |
|---|---|---|
| `NASDAQ`, `NYSE` | United States | none |
| `LON` | London | `.L` |
| `AMS` | Amsterdam | `.AS` |
| `EPA` | Paris | `.PA` |
| `XETR` | Frankfurt | `.DE` |
| `IBIS2`, `NNDX` | Priced from Frankfurt | `.DE` |

Write US share classes with a dot, such as `BRK.B`. To add a market, edit `EXCHANGE_YF_SUFFIX` in `mymoney/price_fetcher.py`.

## Development

```bash
pip3 install -r requirements-dev.txt bandit
```

```bash
python3 -m pylint mymoney/ web/
```

```bash
python3 -m pytest
```

```bash
bandit -r mymoney/ web/ app.py app_scheduler.py
```

CI runs on pushes and pull requests to `main` and `develop`. The tests must pass and `mymoney/` and `web/` must score 10.00/10. A push to `main` also raises the build number in `version.json` and publishes the Docker image.

## Known limitations

- **Unofficial data sources.** Prices, exchange rates and share sectors come from Yahoo Finance, and ETF breakdowns from JustETF. Either can change or stop working without notice.
- **US ETFs** may have no JustETF data, and then show as "ETF / Fund" in the Portfolio analyser.
- **London prices** may be quoted in pence, so check `.L` values.
- **Missing exchange rates** leave amounts in that currency out of totals.
- **One machine.** The database must be on a local disk, not a network share.
- **Cash history** is not kept: only the current balance of each account is stored.
- **Irish tax rules.** Deemed disposal and DIRT follow Ireland. Set the rates to suit you, and check them yourself.

## Licence

Copyright (C) 2027 gareth-c. MyMoneyManager is free software under the GNU Affero General Public License version 3, and comes with no warranty. See [LICENSE](../LICENSE).

Changes are welcome as pull requests: see [CONTRIBUTING.md](../CONTRIBUTING.md).
