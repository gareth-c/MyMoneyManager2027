"""ZIP import writes only the files that export produces."""

import io
import zipfile
from pathlib import Path

import pytest

from mymoney import data_archive


def _zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    buffer.seek(0)
    return buffer


@pytest.mark.parametrize("name", [
    "data/../web/x.py",
    "config/../app.py",
    "data/cache/../../app.py",
    "data/cache/sub/x.json",
    "data/cache/x.py",
    "data/api_keys.csv",
    "data/backups/backup_1.zip",
    "config/other.yaml",
    "web/x.py",
    "/etc/x",
])
def test_unexpected_path_is_refused_and_nothing_is_written(workdir, name):
    files = {"data/assets.csv": "ID\n", name: "bad"}

    assert data_archive.validate_import_zip(_zip(files))[0] is False
    assert data_archive.import_from_zip(_zip(files))[0] is False
    assert not [path for path in workdir.rglob("*") if path.is_file()]


def test_an_export_imports_again():
    Path("data/cache").mkdir()
    originals = {
        "config/config.yaml": "api:\n  enabled: false\n",
        "data/cache/price_cache.json": "{}",
    }
    for name, body in originals.items():
        Path(name).write_text(body, encoding="utf-8")
    exported = data_archive.create_export_zip()
    for name in originals:
        Path(name).unlink()

    assert data_archive.validate_import_zip(exported)[0] is True
    exported.seek(0)
    assert data_archive.import_from_zip(exported)[0] is True
    for name, body in originals.items():
        assert Path(name).read_text(encoding="utf-8") == body
