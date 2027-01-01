"""Fetch and cache ETF allocation data (countries, sectors) from JustETF."""
# pylint: disable=duplicate-code

import json
import logging
import os
import re
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

warnings.filterwarnings("ignore", module="urllib3")
import requests  # pylint: disable=wrong-import-position

LOG = logging.getLogger(__name__)

_PROFILE_URL = "https://www.justetf.com/en/etf-profile.html"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}
_TIMEOUT = 20
_TTL_DAYS = 7
_CACHE_PATH = Path("data/cache/justetf_cache.json")

# data-testid attribute prefix patterns
_COUNTRY_NAME_PATTERN = re.compile(
    r'data-testid="tl_etf-holdings_countries_value_name">([^<]+)</td>'
)
_COUNTRY_PCT_PATTERN = re.compile(
    r'data-testid="tl_etf-holdings_countries_value_percentage">([^<]+)</span>'
)
_SECTOR_NAME_PATTERN = re.compile(
    r'data-testid="tl_etf-holdings_sectors_value_name">([^<]+)</td>'
)
_SECTOR_PCT_PATTERN = re.compile(
    r'data-testid="tl_etf-holdings_sectors_value_percentage">([^<]+)</span>'
)


def _load_cache() -> dict:
    """Load JustETF cache from disk; return empty dict on missing or corrupt file."""
    try:
        with open(_CACHE_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: dict) -> None:
    """Atomically write the JustETF cache to disk."""
    _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=_CACHE_PATH.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, indent=2)
        Path(tmp).replace(_CACHE_PATH)
    except Exception:  # pylint: disable=broad-except
        os.unlink(tmp)
        raise


def _is_fresh(entry: dict) -> bool:
    """Return True if the cache entry is within the TTL window."""
    fetched_at = entry.get("fetched_at")
    if not fetched_at:
        return False
    try:
        ts = datetime.fromisoformat(fetched_at).replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - ts).total_seconds() / 86400
        return age_days < _TTL_DAYS
    except (ValueError, TypeError):
        return False


def _parse_allocations(html: str) -> Optional[dict]:
    """Extract country and sector allocation lists from JustETF HTML.

    Returns None if no allocation data was found (e.g. page served differently).
    """
    country_names = _COUNTRY_NAME_PATTERN.findall(html)
    country_pcts = _COUNTRY_PCT_PATTERN.findall(html)
    sector_names = _SECTOR_NAME_PATTERN.findall(html)
    sector_pcts = _SECTOR_PCT_PATTERN.findall(html)

    if not country_names and not sector_names:
        return None

    def _zip_to_rows(names: List[str], pcts: List[str]) -> List[dict]:
        rows = []
        for name, pct_str in zip(names, pcts):
            pct_str = pct_str.strip().rstrip("%")
            try:
                rows.append({"name": name.strip(), "pct": float(pct_str)})
            except ValueError:
                pass
        return rows

    return {
        "countries": _zip_to_rows(country_names, country_pcts),
        "sectors": _zip_to_rows(sector_names, sector_pcts),
    }


def _fetch_from_justetf(isin: str) -> Optional[dict]:
    """Fetch ETF allocation data from JustETF for the given ISIN."""
    isin = isin.strip().upper()
    if not isin:
        return None
    try:
        resp = requests.get(
            _PROFILE_URL,
            params={"isin": isin},
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        return _parse_allocations(resp.text)
    except Exception as exc:  # pylint: disable=broad-except
        LOG.warning("JustETF fetch failed for ISIN %s: %s", isin, exc)
        return None


def get_etf_allocations(isin: str) -> Optional[dict]:
    """Return {countries: [{name, pct}], sectors: [{name, pct}]} for an ETF.

    Serves from disk cache when the entry is fresh (< 7 days old).
    Fetches from JustETF and updates the cache otherwise.
    Returns None if the ISIN is blank or the fetch fails.
    """
    isin = isin.strip().upper()
    if not isin:
        return None

    cache = _load_cache()
    entry = cache.get(isin, {})

    if _is_fresh(entry):
        return {k: entry[k] for k in ("countries", "sectors")}

    fetched = _fetch_from_justetf(isin)
    if fetched is None:
        LOG.info("No JustETF allocation data found for ISIN %s", isin)
        return None

    cache[isin] = {**fetched, "fetched_at": datetime.now(timezone.utc).isoformat()}
    try:
        _save_cache(cache)
    except Exception as exc:  # pylint: disable=broad-except
        LOG.warning("Could not save JustETF cache: %s", exc)

    return fetched
