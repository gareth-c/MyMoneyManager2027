# Changelog

## 2027-01-02

Summary: The app has its own icon.

### Added
- A green Euro icon in the browser tab and bookmarks.

## 2027-01-01

Summary: Start of version 3, a fresh public repository.

### Added
- The future RSUs page shows unvested shares at today's price against their value at grant, and what vests in the next year.
- The properties page shows property value today against the price paid, and what is left after mortgages.
- The pensions page shows the pots today and a year ahead: money paid in, plus growth at an assumed 5%.
- The cash page shows cash today and what a year of interest would add, for everyone or one person. It replaces the total, return and tax cards.
- The project is licensed under the AGPL-3.0, with a note on contributing.

### Security
- Files in the data, settings and reports folders are now readable and changeable only by the account that runs the app. Some were open to every user of the host machine. Under Docker you may need `sudo` to read them.
- Import accepts only the files that export produces. A crafted ZIP could write elsewhere in the application.
- Every form now carries a token, so another website cannot submit changes while you are signed in. A page left open too long may ask you to reload it.
- Settings, password and import writes replace each file in one step. While a file was being written, sign-in could appear not to be set up, which left the setup page open. A newly created settings or imported file is readable only by its owner.

### Changed
- Carried over the version 2 application.
- Records are moving from CSV files into one SQLite database. When version 2 data is found, a Migrate to v3 page takes an owner-only copy of the data files, imports every record, checks the result and leaves the CSV files untouched. Nothing else runs until it has.
- Backups now hold a copy of the database. Export still produces CSV files, and import accepts a backup, an export or a version 2 ZIP, changing nothing unless every record can be read.
- The README and in-app documentation describe version 3, including how to upgrade from version 2 and go back, with screenshots of made-up data. The HTML copy of the README now looks like the web app.
- The build checks run once, on the Python version the image uses, and skip changes that only touch documentation.

### Removed
- The REST API, API keys and the API access settings. The app is used through the web only, so companion apps that used the API no longer work with it.
