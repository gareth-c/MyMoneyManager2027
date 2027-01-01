"""Shared fixtures. Every test runs in an empty temporary folder, never on real data."""

import pytest


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    """Run the test inside a temporary folder with empty data/ and config/."""
    (tmp_path / "data").mkdir()
    (tmp_path / "config").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path
