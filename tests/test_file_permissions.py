"""Files the app creates or already holds are closed to other users of the machine."""

import os
import runpy
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_gunicorn_creates_owner_only_files():
    """Gunicorn sets this umask on its workers, and so on every file they create."""
    assert runpy.run_path(str(ROOT / "gunicorn_config.py"))["umask"] == 0o077


def test_start_up_closes_existing_files(tmp_path):
    """The container's start script tightens old files before anything else runs."""
    for name, program in (("python3", "touch data/cache/backfilled"), ("gunicorn", "exit 0")):
        stub = tmp_path / "bin" / name
        stub.parent.mkdir(exist_ok=True)
        stub.write_text(f"#!/bin/sh\n{program}\n")
        stub.chmod(0o755)
    old = [tmp_path / "data/cache/old.json", tmp_path / "config/config.yaml",
           tmp_path / "reports/old.csv"]
    for path in old:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("made up")
        path.chmod(0o666)
    shutil.copy(ROOT / "docker-entrypoint.sh", tmp_path)

    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    subprocess.run(["bash", "docker-entrypoint.sh"], cwd=tmp_path, env=env, check=True,
                   capture_output=True)

    for path in old + [tmp_path / "data/cache/backfilled"]:
        assert path.stat().st_mode & 0o077 == 0, path
