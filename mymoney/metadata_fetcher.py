"""Fetch and cache per-symbol metadata (sector, industry, country) from Yahoo Finance."""
# pylint: disable=duplicate-code

import json
import logging
import os
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

warnings.filterwarnings("ignore", module="urllib3")
import requests  # pylint: disable=wrong-import-position,wrong-import-order
from mymoney.price_fetcher import yf_ticker  # pylint: disable=wrong-import-position

LOG = logging.getLogger(__name__)

_SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
_SOURCE = "search"  # cache entries from any other source are fetched again
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_TIMEOUT = 5
_TTL_DAYS = 7
_CACHE_PATH = Path("data/cache/metadata_cache.json")

EXCHANGE_COUNTRY: Dict[str, str] = {
    "NASDAQ": "United States",
    "NYSE": "United States",
    "NNDX": "United States",
    "LON": "United Kingdom",
    "AMS": "Netherlands",
    "EPA": "France",
    "XETR": "Germany",
    "IBIS2": "Germany",
}


# Yahoo's sector names, translated to the ones JustETF uses so the two add together
SECTOR_NAMES: Dict[str, str] = {
    "Basic Materials": "Non-Energy Materials",
    "Communication Services": "Telecommunication",
    "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples",
    "Financial Services": "Finance",
    "Healthcare": "Health Care",
}


def _load_cache() -> dict:
    """Load the metadata cache from disk; return empty dict on missing or corrupt file."""
    try:
        with open(_CACHE_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: dict) -> None:
    """Atomically write the metadata cache to disk."""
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
    """Return True if the cache entry was fetched within the TTL window."""
    fetched_at = entry.get("fetched_at")
    if not fetched_at or entry.get("source") != _SOURCE:
        return False
    try:
        ts = datetime.fromisoformat(fetched_at).replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - ts).total_seconds() / 86400
        return age_days < _TTL_DAYS
    except (ValueError, TypeError):
        return False


def _fallback(exchange: str) -> dict:
    """Return a metadata dict derived from the exchange code alone."""
    return {
        "sector": "Unknown",
        "industry": "Unknown",
        "country": EXCHANGE_COUNTRY.get(exchange.upper(), "Unknown"),
        "quote_type": "EQUITY",
    }


def _fetch_from_yf(ticker: str, exchange: str) -> Optional[dict]:
    """Look a ticker up in Yahoo Finance search, or None if it cannot be found.

    Search gives sector and industry for shares but no country, so the country
    still comes from the exchange.
    """
    try:
        resp = requests.get(
            _SEARCH_URL,
            params={"q": ticker, "quotesCount": 6, "newsCount": 0},
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        quotes = resp.json().get("quotes") or []
        match = next((q for q in quotes if q.get("symbol") == ticker.upper()), None)
        if match is None:
            return None
        sector = match.get("sector")
        return {
            **_fallback(exchange),
            "sector": SECTOR_NAMES.get(sector, sector) or "Unknown",
            "industry": match.get("industry") or "Unknown",
            "quote_type": match.get("quoteType") or "EQUITY",
        }
    except Exception as exc:  # pylint: disable=broad-except
        LOG.warning("Metadata fetch failed for %s: %s", ticker, exc)
        return None


def get_asset_metadata(symbol: str, exchange: str) -> dict:
    """Return {sector, industry, country, quote_type} for a symbol.

    Serves from disk cache when the entry is fresh (< 7 days old).
    Fetches from Yahoo Finance and updates the cache otherwise.
    Falls back to exchange-derived country on any fetch failure.
    """
    ticker = yf_ticker(symbol, exchange)
    cache = _load_cache()
    entry = cache.get(ticker, {})

    if _is_fresh(entry):
        return {k: entry[k] for k in ("sector", "industry", "country", "quote_type")}

    fetched = _fetch_from_yf(ticker, exchange)
    if fetched is None:
        fetched = _fallback(exchange)

    cache[ticker] = {**fetched, "source": _SOURCE,
                     "fetched_at": datetime.now(timezone.utc).isoformat()}
    try:
        _save_cache(cache)
    except Exception as exc:  # pylint: disable=broad-except
        LOG.warning("Could not save metadata cache: %s", exc)

    return fetched
