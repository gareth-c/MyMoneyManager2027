"""Details for the AI export review that the app does not otherwise hold.

Saved in the database. Free text is scrubbed of account numbers
before it is saved or exported.
"""

import json
import re
import sqlite3
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Dict, List

from mymoney import db

PROFILE_NAME = "ai_export_profile"

WRAPPERS = ("Taxable", "Bare trust", "Pension", "PRSA", "AVC")

# (key, label, placeholder): household-wide answers; per-person ones live on each profile.
FIELDS = (
    ("spend", "Annual household spend", "Yearly amount"),
    ("goals", "Goals", "Retire at 60, fund education, CAT planning"),
    ("emergency_fund", "Cash earmarked: emergency fund", "Amount"),
    ("bond_purchase", "Cash earmarked: planned bond purchase", "Amount"),
    ("other_earmarked", "Cash earmarked: other", "Amount"),
)

_ACCOUNT_PATTERNS = (
    re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,3})?\b"),  # IBAN
    re.compile(r"\b\d{2}-\d{2}-\d{2}\b"),  # sort code
    re.compile(r"\d(?:[ -]?\d){7,}"),  # long digit runs: account and card numbers
)


# Account and platform names never hold amounts, so shorter identifiers can go too.
_LABEL_PATTERNS = (
    # letter-prefixed account IDs
    re.compile(r"\b[A-Z]{1,3}[- ]?\d(?:[ ./-]*\d){4,}\b", re.IGNORECASE),
) + _ACCOUNT_PATTERNS + (
    re.compile(r"\d(?:[ ./-]*\d){5,}"),  # six or more digits, however separated
)


def _normalise(text: str) -> str:
    """Flatten text so invisible characters, odd spaces and dashes cannot split a number."""
    kept = []
    for char in unicodedata.normalize("NFKC", text):
        category = unicodedata.category(char)
        if category != "Cf":  # zero-width and other invisible formatting characters
            kept.append("-" if category == "Pd" or char == "\u2212" else char)
    return " ".join("".join(kept).split())


def scrub(text: str, patterns: tuple = _ACCOUNT_PATTERNS) -> str:
    """Remove recognised account numbers from free text and keep it to one line."""
    text = _normalise(text)
    for pattern in patterns:
        text = pattern.sub("[removed]", text)
    return text


def scrub_label(text: str) -> str:
    """Scrub an account, platform, provider or property name more strictly."""
    return scrub(text, _LABEL_PATTERNS)


def complete(data) -> Dict:
    """Return saved answers with any missing part filled in."""
    if not isinstance(data, dict):
        data = {}
    data.setdefault("fields", {})
    data.setdefault("wrappers", {})
    data.setdefault("liabilities", "")
    return data


def load_profile() -> Dict:
    """Return the saved profile, or empty values if there is none."""
    with db.connect() as conn:
        row = conn.execute("SELECT value FROM settings_json WHERE name = ?",
                           (PROFILE_NAME,)).fetchone()
    try:
        return complete(json.loads(row["value"]) if row else {})
    except ValueError:
        return complete({})


def write_profile(conn: sqlite3.Connection, data: Dict) -> None:
    """Store the answers, replacing any saved before."""
    conn.execute(
        "INSERT INTO settings_json (name, value) VALUES (?, ?) "
        "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
        (PROFILE_NAME, json.dumps(data)),
    )


def save_profile(fields: Dict[str, str], wrappers: Dict[str, str], liabilities: str) -> None:
    """Scrub and save the profile."""
    data = {
        "fields": {key: scrub(fields.get(key, "").strip()) for key, _, _ in FIELDS},
        "wrappers": {k: v for k, v in wrappers.items() if v in WRAPPERS},
        "liabilities": "\n".join(scrub(line) for line in liabilities.splitlines() if line.strip()),
    }
    with db.connect() as conn:
        write_profile(conn, data)


def _amount(text: str) -> Decimal:
    """Parse a typed amount such as '250,000' or '€1200'; zero if unreadable."""
    try:
        value = Decimal(re.sub(r"[^\d.]", "", text) or "0")
    except InvalidOperation:
        return Decimal("0")
    return value


def parse_liabilities(text: str) -> List[Dict]:
    """Parse one liability per line: name; balance; rate; monthly payment; end date."""
    rows = []
    for line in text.splitlines():
        parts = [part.strip() for part in line.split(";")]
        if not parts[0]:
            continue
        parts += [""] * (5 - len(parts))
        rows.append({
            "name": parts[0], "balance": _amount(parts[1]), "rate": parts[2],
            "monthly": parts[3], "end": parts[4],
        })
    return rows
