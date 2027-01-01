# pylint: disable=duplicate-code
"""Application configuration loader.

Reads ``config/config.yaml`` and exposes typed settings with sensible defaults.
All public functions are safe to call even when the config file is absent.

Loaded keys
-----------
reporting.base_currency
    ISO currency code used to standardise net worth figures (default: ``EUR``).

reporting.income_tax_percentage
    Income tax percentage (marginal rate) applied to RSU valuations for
    post-tax calculations (default: ``0``).

reporting.capital_gains_tax_percentage
    Capital gains tax percentage applied to investment gains for post-tax
    valuations (default: ``0``).

reporting.deemed_disposal_tax_percentage
    Deemed disposal tax percentage applied to ETF unrealized gains
    (default: ``0``).

reporting.inflation_percentage
    Annual inflation percentage used for pension projection models
    (default: ``2.0``).

owners.names
    Semicolon-delimited owner names controlling display order (default:
    ``Alex;Sam;Jo``).
"""

import logging
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from mymoney import db
from mymoney.user_model import User
from mymoney.user_store import UserStore

LOG = logging.getLogger(__name__)

_CONFIG_PATH = Path("config/config.yaml")
_DEFAULT_BASE_CURRENCY = "EUR"
_DEFAULT_USER = User(
    name="Bob Stocks",
    date_of_birth=date(1985, 6, 15),
    retirement_age=67,
    role="Parent",
)


def _load_raw() -> dict:
    """Load and return raw YAML content, or an empty dict on any read error."""
    if not _CONFIG_PATH.exists():
        LOG.warning("Config file not found at %s — using defaults.", _CONFIG_PATH)
        return {}
    with open(_CONFIG_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def get_base_currency() -> str:
    """Return the ISO currency code used to standardise net worth.

    Reads ``reporting.base_currency`` from ``config/config.yaml``.
    Falls back to ``'EUR'`` if the key or file is missing.
    """
    return (
        _load_raw()
        .get("reporting", {})
        .get("base_currency", _DEFAULT_BASE_CURRENCY)
        .upper()
        .strip()
    )


def get_all_users() -> List[User]:
    """Return all users from the database or default fallback.

    Returns a default fallback user "Bob Stocks" if none are stored.
    """
    users = UserStore().load_all()
    if users:
        return users
    # Fall back to the default user if none are stored
    return [_DEFAULT_USER]


def get_user(name: str) -> Optional[User]:
    """Return a single user by name (case-insensitive). Returns None if not found."""
    users = get_all_users()
    for user in users:
        if user.name.lower() == name.lower():
            return user
    return None


def get_owner_order() -> List[str]:
    """Return the ordered list of owner display names.

    Reads the stored users. Falls back to
    ``owners.names`` from ``config/config.yaml`` for backward compatibility.
    If neither exists, uses the default fallback user "Bob Stocks".
    """
    # Try the stored users
    users = [] if db.needs_migration() else UserStore().load_all()
    if users:
        return [u.name for u in users]

    # Fall back to config.yaml for backward compatibility
    names_str: str = _load_raw().get("owners", {}).get("names", "")
    if names_str:
        return [n.strip().title() for n in names_str.split(";") if n.strip()]

    # Fall back to default user
    return [_DEFAULT_USER.name]


def get_owner_retirement_dates() -> Dict[str, Optional[date]]:
    """Return retirement dates for all owners.

    Calculates retirement dates from user profiles (DOB + retirement age).
    For backward compatibility, falls back to ``owners.retirement_dates``
    in ``config/config.yaml`` if no users are stored.
    """
    users = get_all_users()
    result = {}
    for user in users:
        result[user.name] = user.retirement_date
    return result


def get_income_tax_percentage() -> float:
    """Return the income tax percentage (marginal rate) for RSU valuations.

    Reads ``reporting.income_tax_percentage`` from ``config/config.yaml``.
    This is the marginal income tax rate applied when calculating post-tax
    RSU values. Value should be between 0 and 100 (e.g., 37.5 for 37.5%).
    Falls back to 0.0 if the key or file is missing.
    """
    percentage = _load_raw().get("reporting", {}).get("income_tax_percentage", 0.0)
    try:
        return float(percentage)
    except (ValueError, TypeError):
        return 0.0


def get_capital_gains_tax_percentage() -> float:
    """Return the capital gains tax percentage for investment valuations.

    Reads ``reporting.capital_gains_tax_percentage`` from ``config/config.yaml``.
    This is the tax rate applied to unrealized gains when calculating post-tax
    investment values. Value should be between 0 and 100 (e.g., 20 for 20%).
    Falls back to 0.0 if the key or file is missing.
    """
    percentage = _load_raw().get("reporting", {}).get("capital_gains_tax_percentage", 0.0)
    try:
        return float(percentage)
    except (ValueError, TypeError):
        return 0.0


def get_deemed_disposal_tax_percentage() -> float:
    """Return the deemed disposal tax percentage for ETF valuations.

    Reads ``reporting.deemed_disposal_tax_percentage`` from ``config/config.yaml``.
    This is the tax rate applied to unrealized gains on ETFs for deemed disposal
    tax calculations. Value should be between 0 and 100 (e.g., 38 for 38%).
    Falls back to 0.0 if the key or file is missing.
    """
    percentage = _load_raw().get("reporting", {}).get("deemed_disposal_tax_percentage", 0.0)
    try:
        return float(percentage)
    except (ValueError, TypeError):
        return 0.0


def get_inflation_percentage() -> float:
    """Return the annual inflation percentage for pension projections.

    Reads ``reporting.inflation_percentage`` from ``config/config.yaml``.
    Used in retirement planning models to adjust withdrawal amounts and
    calculate real (inflation-adjusted) purchasing power.
    Value should be between 0 and 100 (e.g., 2.0 for 2%).
    Falls back to 2.0 if the key or file is missing.
    """
    percentage = _load_raw().get("reporting", {}).get("inflation_percentage", 2.0)
    try:
        return float(percentage)
    except (ValueError, TypeError):
        return 2.0


def get_pension_target_age() -> int:
    """Return the age a pension should last to (``reporting.pension_target_age``, default 90)."""
    try:
        return int(float(_load_raw().get("reporting", {}).get("pension_target_age", 90)))
    except (ValueError, TypeError):
        return 90


def get_dirt_tax_percentage() -> float:
    """Return the DIRT (Deposit Interest Retention Tax) percentage for savings accounts.

    Reads ``reporting.dirt_tax_percentage`` from ``config/config.yaml``.
    This is the tax rate applied to savings account interest income. Value should
    be between 0 and 100 (e.g., 33 for 33%).
    Falls back to 33.0 if the key or file is missing.
    """
    percentage = _load_raw().get("reporting", {}).get("dirt_tax_percentage", 33.0)
    try:
        return float(percentage)
    except (ValueError, TypeError):
        return 33.0
