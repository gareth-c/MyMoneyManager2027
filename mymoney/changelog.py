"""Read the dated releases from CHANGELOG.md for the in-app "What's new" page.

Only sections headed ``## YYYY-MM-DD`` are releases. Older free-form notes in
the file are not shown.
"""

import re
from datetime import date
from pathlib import Path
from typing import List

CHANGELOG_PATH = Path(__file__).parent.parent / "CHANGELOG.md"
_RELEASE = re.compile(r"^## (\d{4}-\d{2}-\d{2})\s*$")


def parse_releases(text: str) -> List[dict]:
    """Return releases, newest first, as {date, summary, groups{name: [bullets]}}."""
    releases: List[dict] = []
    release = None
    bullets = None
    for line in text.splitlines():
        heading = _RELEASE.match(line)
        if line.startswith("## "):
            release = None
            bullets = None
            if heading:
                release = {
                    "date": date.fromisoformat(heading.group(1)),
                    "summary": "",
                    "groups": {},
                }
                releases.append(release)
        elif release is None:
            continue
        elif line.startswith("Summary:"):
            release["summary"] = line[len("Summary:"):].strip()
        elif line.startswith("### "):
            bullets = release["groups"].setdefault(line[4:].strip(), [])
        elif line.startswith("- ") and bullets is not None:
            bullets.append(line[2:].strip())
    return sorted(releases, key=lambda r: r["date"], reverse=True)


def load_releases() -> List[dict]:
    """Return the releases in the project's changelog, or none if it is missing."""
    try:
        return parse_releases(CHANGELOG_PATH.read_text(encoding="utf-8"))
    except OSError:
        return []
