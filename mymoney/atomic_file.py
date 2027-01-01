"""Replace a file in one step, so readers see the old content or the new, never a part."""

import os
import tempfile
from pathlib import Path

NEW_FILE_MODE = 0o600


def write_atomic(path: Path, data: bytes) -> None:
    """Write data to a temporary file beside path, then rename it over path.

    An existing file keeps its permissions and, where allowed, its owner.
    """
    target = Path(path).resolve()
    try:
        previous = target.stat()
    except FileNotFoundError:
        previous = None

    handle, temp_name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as temp:
            os.fchmod(temp.fileno(), previous.st_mode & 0o7777 if previous else NEW_FILE_MODE)
            if previous:
                try:
                    os.fchown(temp.fileno(), previous.st_uid, previous.st_gid)
                except PermissionError:
                    pass  # only root may hand a file to another user
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_name, target)
    finally:
        Path(temp_name).unlink(missing_ok=True)
