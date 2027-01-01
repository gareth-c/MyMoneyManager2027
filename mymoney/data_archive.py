"""Back up and export to a ZIP, and import such a ZIP again."""

import io
import re
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import yaml

from mymoney import db
from mymoney.atomic_file import write_atomic
from mymoney.csv_export import export_files
from mymoney.migration import MigrationError
from mymoney.restore import DATABASE_FILE, restore

# The only files an export holds, and so the only ones an import may write.
EXPORT_CONFIG_FILE = "config/config.yaml"
EXPORT_DATA_FILES = (
    "assets.csv",
    "cash.csv",
    "properties.csv",
    "pensions.csv",
    "future-rsus.csv",
    "granted-rsus.csv",
    "users.csv",
    "ai_export_profile.json",
    DATABASE_FILE,
)
_CACHE_FILE = re.compile(r"data/cache/[^/\\]+\.json")


def _add_settings_and_cache(zf: zipfile.ZipFile, include_cache: bool) -> None:
    """Add the configuration and, if wanted, the price caches."""
    config_file = Path(EXPORT_CONFIG_FILE)
    if config_file.exists():
        zf.write(config_file, EXPORT_CONFIG_FILE)
    if include_cache:
        cache_dir = Path("data/cache")
        if cache_dir.exists():
            for cache_file in cache_dir.glob("*.json"):
                zf.write(cache_file, f"data/cache/{cache_file.name}")


def _snapshot(folder: str) -> Path:
    """Copy the database, recent writes included, into a single file in folder."""
    target = Path(folder) / DATABASE_FILE
    with db.connect() as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")
    return target


def _create_zip(include_cache: bool, data_files: Callable) -> io.BytesIO:
    """Create a ZIP of the files data_files(snapshot) returns, with settings and cache."""
    with tempfile.TemporaryDirectory() as folder:
        files = data_files(_snapshot(folder))
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        _add_settings_and_cache(zf, include_cache)
        for name, body in files.items():
            zf.writestr(f"data/{name}", body)
    zip_buffer.seek(0)
    return zip_buffer


def create_export_zip(include_cache: bool = True) -> io.BytesIO:
    """Create a ZIP with the records as CSV files, readable outside the app."""
    return _create_zip(include_cache, export_files)


def create_backup_zip() -> io.BytesIO:
    """Create a ZIP holding a copy of the database, the settings and the caches."""
    return _create_zip(True, lambda snapshot: {DATABASE_FILE: snapshot.read_bytes()})


def _is_export_path(name: str) -> bool:
    """Return True if a ZIP entry name is one that export produces."""
    if name == EXPORT_CONFIG_FILE or _CACHE_FILE.fullmatch(name):
        return True
    return name.startswith("data/") and name[len("data/"):] in EXPORT_DATA_FILES


def validate_import_zip(zip_file: io.BytesIO) -> Tuple[bool, str, Dict[str, List[str]]]:
    """Validate ZIP file contents before import.

    Returns:
        (is_valid, error_message, file_structure)
    """
    try:
        with zipfile.ZipFile(zip_file, "r") as zf:
            files = zf.namelist()
            if not files:
                return False, "ZIP file is empty", {}

            # Organize files by category
            structure = {
                "config": [],
                "data": [],
                "cache": [],
                "invalid": [],
            }

            for file in files:
                if file.endswith("/"):
                    continue
                if not _is_export_path(file):
                    structure["invalid"].append(file)
                elif file == EXPORT_CONFIG_FILE:
                    structure["config"].append(file)
                elif file.startswith("data/cache/"):
                    structure["cache"].append(file)
                else:
                    structure["data"].append(file)

            if structure["invalid"]:
                return False, (
                    f"ZIP contains unexpected files: {', '.join(structure['invalid'][:3])}"
                ), structure

            return True, "", structure

    except zipfile.BadZipFile:
        return False, "Invalid ZIP file format", {}
    except Exception as e:  # pylint: disable=broad-except
        return False, f"Error reading ZIP file: {str(e)}", {}


def import_from_zip(zip_file: io.BytesIO, import_cache: bool = True) -> Tuple[bool, str]:
    """Import a backup or an export, or a version 2 ZIP.

    Records are checked before anything changes; settings and caches follow them.

    Args:
        zip_file: ZIP file to import
        import_cache: Whether to import cache files

    Returns:
        (success, message)
    """
    try:
        with zipfile.ZipFile(zip_file, "r") as zf:
            entries = [info for info in zf.infolist() if not info.filename.endswith("/")]
            # Check every name before writing anything
            for info in entries:
                if not _is_export_path(info.filename):
                    return False, f"Rejected unexpected file in ZIP: {info.filename}"
            contents = {info.filename: zf.read(info) for info in entries}

        config = contents.get(EXPORT_CONFIG_FILE)
        if config is not None and not isinstance(yaml.safe_load(config), dict):
            return False, "The config file in the ZIP does not hold settings."
        records = {name[len("data/"):]: body for name, body in contents.items()
                   if name.startswith("data/") and not name.startswith("data/cache/")}
        if records:
            restore(records)

        for name, body in contents.items():
            if name == EXPORT_CONFIG_FILE or (import_cache and name.startswith("data/cache/")):
                Path(name).parent.mkdir(parents=True, exist_ok=True)
                write_atomic(Path(name), body)

        return True, "Data imported successfully"

    except MigrationError as exc:
        return False, f"Nothing was imported. {'; '.join(exc.problems[:3])}"
    except Exception as e:  # pylint: disable=broad-except
        return False, f"Import failed: {str(e)}"
