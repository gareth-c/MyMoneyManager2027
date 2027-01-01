# Version 3: move from CSV files to SQLite

Version 2 stores data in CSV files. Version 3 stores it in one SQLite database. Pages should behave
as they do now.

Version 3 is web only: the REST API and API keys of version 2 have been removed. An existing
`data/api_keys.csv` is ignored and left where it is.

## Why

- Saves rewrite a whole CSV file with no file locking, and production runs at least two server
  processes. Two saves at the same moment can lose one of them.
- Every new field needs store changes and special handling for old files. A database gives one
  numbered upgrade path.

Speed is not a reason: the data is small.

## 1. Where v3 lives

This repository, started without version 2's history. It is built and tested locally first, then
pushed to a new public GitHub repository whose CI publishes the image. After the first build, the
container package has to be set to public by hand.

Existing installs change the image line in `docker-compose.yml` and keep their `data` and `config`
folders.

## 2. Work, one commit or pull request each

1. **Tests first.** Add pytest and a CI step. For each of the six stores: save, reload, upsert,
   delete, and compare every field. Run them against the CSV stores before changing anything.
2. **Database layer.** `mymoney/db.py` using the standard `sqlite3` module: open
   `data/mymoney.db`, turn on WAL and foreign keys, set a busy timeout, and apply numbered schema
   steps tracked in `PRAGMA user_version`.
3. **Stores.** Rewrite them one at a time behind their current method names. The same tests must
   pass. Replace load-all-then-save-all with single-row `INSERT`, `UPDATE` and `DELETE`, each in a
   transaction; otherwise the lost-save problem stays.
4. **Direct file readers.** Move these onto the stores: orphaned owners and owner deletion in
   `web/routes/settings.py`, the startup column upgrades in `web/__init__.py`, and
   `scripts/migrate_backfill_networth_timeseries.py` (which also assumes euros).
5. **Migration** (section 4).
6. **Backup, export and import** (section 5).
7. **Docs and release.** README (both copies), Documentation page, project guide, changelog.

## 3. Schema

| Table | From | Notes |
|---|---|---|
| `assets` | `assets.csv` | Includes vested RSUs (type `R`) |
| `future_rsus` | `future-rsus.csv` | |
| `cash_accounts` | `cash.csv` | |
| `properties`, `property_owners` | `properties.csv` | One row per owner instead of `A;B` |
| `pensions` | `pensions.csv` | |
| `users` | `users.csv` | |
| `settings_json` | `ai_export_profile.json` | One named JSON value |

- IDs stay the same text UUIDs, so bookmarks keep working.
- Money and share counts are `TEXT`, read back as `Decimal`. SQLite's `REAL` would round them.
- Dates are ISO text. Blank optional fields are `NULL`.
- Add no new uniqueness rules beyond IDs at first. Existing files may hold duplicates that the
  current matching (pension by provider and owner, property by name, cash by owner, institution
  and currency) never removed.

Stay as files: `config/config.yaml`, the price, exchange rate, sector and net worth caches, and
the scheduler log.

## 4. Migrating existing data

When CSV files exist and `data/mymoney.db` does not, the app shows a **Migrate to v3** page and
nothing else, and scheduled jobs do not run. A new install never sees it. The page sits
behind the existing sign-in and states what will happen before the user starts it.

1. Hold a file lock, so two server processes or two clicks cannot migrate at once.
2. Copy every data file to `data/backups/pre_v3_<timestamp>/`, readable by its owner only.
3. Apply the existing ID and ISIN column upgrades to the CSV files.
4. Import into `data/mymoney.db.tmp` in one transaction.
5. Check, and stop on any difference:
   - Row counts match the raw file rows, not the parsed ones. The current loaders skip a bad row
     with only a log line, which would lose it for good here.
   - Every field of every record matches what the CSV store loads.
   - Totals per owner and per currency match.
6. Rename the temporary file to `mymoney.db`. Leave the CSV files where they are, untouched.
7. Show what was imported.

Refuse to migrate, with a message saying what to do, if `granted-rsus.csv` still holds rows (run
a version 2 release that still moves them first) or a row cannot be read (fix or remove it).

## 5. Backup, export and import

- Back up with SQLite's backup API. Copying the file while WAL is on can miss recent writes.
- Keep **Export** producing CSV files, so data can still be read and edited outside the app.
- **Import** accepts both v3 backups and v2 ZIP files; a v2 file goes through the migration.
  Keep the path checks on ZIP contents, and replace the database only after the checks pass.

## 6. Going back to v2

The CSV files are left as they were on upgrade day, so the v2 image starts from that point.
Anything entered in v3 afterwards is only in the database: export to CSV first and copy those
files into `data/`. Test this once before release.

## 7. Done means

- A copy of a real v2 data folder migrates with matching counts, fields and totals.
- Net worth and every report show the same figures before and after.
- Two processes saving at the same time keep both changes.
- A version 2 backup imports into a fresh version 3 install.
- A migration that is interrupted leaves no database behind and succeeds on the next start.

## Also to settle in v3

- Each server process appears to start its own scheduler, so jobs may run more than once. Confirm
  from the logs, and if so run the scheduler in one place.
- Deleting an orphaned owner does not appear to touch properties. Decide what it should do.
