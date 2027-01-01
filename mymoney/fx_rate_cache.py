"""FX rate caching module for persistent currency conversion rates.

Stores FX rates to disk (data/cache/fx_rate_cache.json) to avoid repeated API calls.
Rates are cached with timestamps to enable expiration-based refresh.
"""

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Dict, Optional, Tuple

from mymoney.price_fetcher import fetch_fx_rate

# Cache file path
CACHE_DIR = Path(__file__).parent.parent / "data" / "cache"
FX_CACHE_FILE = CACHE_DIR / "fx_rate_cache.json"

# Cache expiration time in seconds (24 hours)
CACHE_EXPIRATION_SECONDS = 86400


def _ensure_cache_dir() -> None:
    """Ensure cache directory exists."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)


def load_fx_rate_cache() -> Dict[str, Dict[str, object]]:
    """Load FX rate cache from disk.

    Returns:
        Dict with structure: {
            "rates": {"EUR/USD": "1.1234", ...},
            "timestamp": "2026-06-01T12:00:00"
        }
    """
    _ensure_cache_dir()

    if not FX_CACHE_FILE.exists():
        return {"rates": {}, "timestamp": None}

    try:
        with open(FX_CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        # If cache is corrupted, return empty cache
        return {"rates": {}, "timestamp": None}


def save_fx_rate_cache(cache: Dict[str, Dict[str, object]]) -> None:
    """Save FX rate cache to disk.

    Args:
        cache: Dict with structure: {
            "rates": {"EUR/USD": "1.1234", ...},
            "timestamp": "2026-06-01T12:00:00"
        }
    """
    _ensure_cache_dir()

    with open(FX_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2)


def is_cache_expired() -> bool:
    """Check if FX rate cache has expired (older than 24 hours).

    Returns:
        True if cache is expired or doesn't exist, False otherwise
    """
    cache = load_fx_rate_cache()
    timestamp_str = cache.get("timestamp")

    if not timestamp_str:
        return True

    try:
        timestamp = datetime.fromisoformat(timestamp_str)
        age_seconds = (datetime.now() - timestamp).total_seconds()
        return age_seconds > CACHE_EXPIRATION_SECONDS
    except (ValueError, TypeError):
        return True


def get_cached_fx_rate(from_ccy: str, to_ccy: str) -> Optional[Decimal]:
    """Get FX rate from cache (returns None if not cached).

    Args:
        from_ccy: Source currency code (e.g., "EUR")
        to_ccy: Target currency code (e.g., "USD")

    Returns:
        Decimal rate or None if not in cache
    """
    cache = load_fx_rate_cache()
    rates = cache.get("rates", {})
    key = f"{from_ccy}/{to_ccy}"

    if key in rates:
        return Decimal(str(rates[key]))

    return None


def fetch_and_cache_fx_rate(from_ccy: str, to_ccy: str) -> Tuple[Decimal, bool]:
    """Fetch FX rate from API and update cache.

    Args:
        from_ccy: Source currency code
        to_ccy: Target currency code

    Returns:
        Tuple of (rate, updated) where updated=True if rate was fetched fresh
    """
    key = f"{from_ccy}/{to_ccy}"
    cache = load_fx_rate_cache()
    cached_rate = get_cached_fx_rate(from_ccy, to_ccy)
    if cached_rate and not _is_stale(cache.get("fetched", {}).get(key)):
        return cached_rate, False

    rate = fetch_fx_rate(from_ccy, to_ccy)
    if rate is None:
        # Keep the old rate if there is one; never store the 1:1 stand-in
        return cached_rate or Decimal("1"), False

    cache.setdefault("rates", {})[key] = str(rate)
    cache.setdefault("fetched", {})[key] = datetime.now().isoformat()
    cache["timestamp"] = datetime.now().isoformat()
    save_fx_rate_cache(cache)
    return rate, True


def _is_stale(fetched: Optional[str]) -> bool:
    """Return True if a rate fetched at this time should be fetched again."""
    if not fetched:
        return True
    try:
        age = datetime.now() - datetime.fromisoformat(fetched)
    except (ValueError, TypeError):
        return True
    return age.total_seconds() > CACHE_EXPIRATION_SECONDS


def update_all_fx_rates(base_ccy: str = "EUR") -> Dict[str, int]:
    """Update all commonly used FX rates.

    Args:
        base_ccy: Base currency to convert to (default: EUR)

    Returns:
        Dict with counts: {"updated": N, "cached": N, "failed": N}
    """
    # Common currencies to maintain rates for
    currencies = ["USD", "EUR", "GBP"]

    updated_count = 0
    cached_count = 0
    failed_count = 0

    for ccy in currencies:
        if ccy == base_ccy:
            continue

        try:
            _, was_updated = fetch_and_cache_fx_rate(ccy, base_ccy)
            if was_updated:
                updated_count += 1
            else:
                cached_count += 1
        except Exception:  # pylint: disable=broad-except
            failed_count += 1

    return {
        "updated": updated_count,
        "cached": cached_count,
        "failed": failed_count,
    }


def clear_fx_rate_cache() -> None:
    """Clear all cached FX rates."""
    save_fx_rate_cache({"rates": {}, "timestamp": None})


def rate_for_request(from_ccy: str, to_ccy: str,
                       rate_cache: Dict[str, Decimal]) -> Decimal:
    """Get FX rate from cache, fetching if not already cached.

    Uses a two-level cache:
    1. In-memory request cache (rate_cache parameter)
    2. Persistent disk cache (fx_rate_cache.json)

    Args:
        from_ccy: Source currency
        to_ccy: Target currency
        rate_cache: In-memory cache dict (modified in place)

    Returns:
        Exchange rate as Decimal, or Decimal("1") if same currency or fetch fails
    """

    if from_ccy == to_ccy:
        return Decimal("1")

    cache_key = f"{from_ccy}_{to_ccy}"

    # Check in-memory request cache first
    if cache_key in rate_cache:
        return rate_cache[cache_key]

    # Check persistent cache and fetch/update if needed
    rate, _ = fetch_and_cache_fx_rate(from_ccy, to_ccy)
    rate_cache[cache_key] = rate

    return rate
