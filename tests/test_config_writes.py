"""A config save never leaves a half-written file that reads as "no password set"."""

import os
from pathlib import Path

import pytest
import yaml

import setup_auth
from mymoney import auth, data_archive
from web.routes import settings

CONFIG = Path("config/config.yaml")
ORIGINAL = "authentication:\n  enabled: true\n  password_hash: existing-hash\n"


def _save_settings():
    settings._save_config(yaml.safe_load(ORIGINAL))


def _save_password():
    assert auth.save_password_hash("new-hash")


def _run_setup_script():
    setup_auth.main()


def _import_config():
    exported = data_archive.create_export_zip()
    assert data_archive.import_from_zip(exported)[0]


WRITERS = [_save_settings, _save_password, _run_setup_script, _import_config]


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    CONFIG.write_text(ORIGINAL, encoding="utf-8")
    monkeypatch.setattr(setup_auth.getpass, "getpass", lambda prompt: "a-test-password")


@pytest.mark.parametrize("writer", WRITERS)
def test_sign_in_stays_set_while_saving(monkeypatch, writer):
    """Look at the file, as another process would, each time data is about to land."""
    seen = []
    real_replace, real_open = os.replace, open

    def look():
        with real_open(CONFIG, encoding="utf-8") as handle:
            config = yaml.safe_load(handle) or {}
        seen.append(bool(config.get("authentication", {}).get("password_hash")))

    def spying_replace(source, target, **kwargs):
        look()
        real_replace(source, target, **kwargs)
        look()

    def spying_open(file, mode="r", *args, **kwargs):
        handle = real_open(file, mode, *args, **kwargs)
        if "w" in mode:
            look()
        return handle

    monkeypatch.setattr(os, "replace", spying_replace)
    monkeypatch.setattr("builtins.open", spying_open)
    writer()

    assert seen and all(seen)


@pytest.mark.parametrize("writer", WRITERS)
def test_failed_save_keeps_the_old_file(monkeypatch, writer):
    def fail(*args, **kwargs):
        raise OSError("disk full")

    CONFIG.chmod(0o640)
    monkeypatch.setattr(os, "fsync", fail)
    try:
        writer()
    except (OSError, AssertionError):
        pass

    assert CONFIG.read_text(encoding="utf-8") == ORIGINAL
    assert list(CONFIG.parent.iterdir()) == [CONFIG]


@pytest.mark.parametrize("writer", WRITERS)
def test_save_keeps_the_file_permissions(writer):
    CONFIG.chmod(0o640)
    writer()

    assert CONFIG.stat().st_mode & 0o777 == 0o640


def test_a_new_config_is_private_to_its_owner():
    CONFIG.unlink()
    assert auth.save_password_hash("new-hash")

    assert CONFIG.stat().st_mode & 0o777 == 0o600
