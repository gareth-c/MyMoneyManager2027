"""Fetch end-of-month closing prices directly from the Yahoo Finance chart API."""

import logging
import time
import warnings
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

# urllib3 v2 warns about macOS LibreSSL at import time — suppress before loading requests
warnings.filterwarnings("ignore", module="urllib3")
import requests  # pylint: disable=wrong-import-position

LOG = logging.getLogger(__name__)

_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_TIMEOUT = 30

# FX rate cache: maps (from_ccy, to_ccy) → (rate, timestamp)
# Cache expires after 5 minutes to balance freshness and API call reduction
_FX_CACHE: Dict[Tuple[str, str], Tuple[Decimal, float]] = {}
_FX_CACHE_TTL = 300  # 5 minutes

# Maps internal exchange codes to Yahoo Finance ticker suffixes.
# US exchanges need no suffix.  Add new entries as new exchanges appear.
EXCHANGE_YF_SUFFIX: Dict[str, str] = {
    "LON": ".L",       # London Stock Exchange
    "AMS": ".AS",      # Euronext Amsterdam
    "EPA": ".PA",      # Euronext Paris
    "XETR": ".DE",     # Frankfurt XETRA
    "IBIS2": ".DE",    # Börse Stuttgart (Stuttgart Stock Exchange) — uses .DE suffix like XETRA
    "NNDX": ".DE",     # Mapped to Frankfurt — confirm if prices look wrong
    "NASDAQ": "",      # US — no suffix
    "NYSE": "",        # US — no suffix
}


def yf_ticker(symbol: str, exchange: str) -> str:
    """Return the Yahoo Finance ticker for a symbol on a given exchange.

    Appends the appropriate suffix based on the exchange code.
    Unknown exchanges fall back to the bare symbol (US assumed).
    Yahoo writes US share classes with a hyphen, so BRK.B becomes BRK-B.
    """
    if exchange.upper() in ("NASDAQ", "NYSE"):
        symbol = symbol.replace(".", "-")
    suffix = EXCHANGE_YF_SUFFIX.get(exchange.upper(), "")
    return f"{symbol}{suffix}"


def _last_day_of_month(d: date) -> date:
    """Return the last calendar day of the month containing d."""
    if d.month == 12:
        return date(d.year + 1, 1, 1) - timedelta(days=1)
    return date(d.year, d.month + 1, 1) - timedelta(days=1)


def _to_unix(d: date) -> int:
    """Convert a date to a UTC Unix timestamp (start of day)."""
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def _parse_response(data: dict) -> Tuple[List[int], List[Optional[float]]]:
    """Extract timestamp and adjusted-close lists from a chart API response."""
    result = data["chart"]["result"][0]
    timestamps: List[int] = result["timestamp"]
    adj_closes: List[Optional[float]] = (
        result["indicators"]["adjclose"][0]["adjclose"]
    )
    return timestamps, adj_closes


def fetch_monthly_closes(
    symbol: str,
    exchange: str,
    start: date,
    end: date,
) -> Dict[str, float]:
    """Fetch end-of-month adjusted closing prices for a symbol over a date range.

    Derives the Yahoo Finance ticker from the symbol and exchange code, then
    calls the Yahoo Finance v8 chart API with a monthly interval.

    Args:
        symbol:   Stock ticker symbol (e.g. 'AAPL', 'IUSE').
        exchange: Exchange code from the data store (e.g. 'LON', 'AMS').
        start:    First date to include (inclusive; month is used).
        end:      Last date to include (inclusive; month is used).

    Returns:
        A dict mapping ISO date strings (last calendar day of each month)
        to adjusted closing prices.  Returns an empty dict on failure.
    """
    ticker = yf_ticker(symbol, exchange)
    LOG.info("Fetching %s (%s)  %s → %s", ticker, exchange, start, end)

    timestamps, adj_closes = _fetch_raw(ticker, start, end)
    if timestamps is None:
        return {}

    result: Dict[str, float] = {}
    for ts, price in zip(timestamps, adj_closes):
        if price is None:
            continue
        candle_date = datetime.fromtimestamp(ts, tz=timezone.utc).date()
        result[_last_day_of_month(candle_date).isoformat()] = round(float(price), 4)

    LOG.info("Received %d monthly closes for %s", len(result), ticker)
    return result


def fetch_daily_closes(
    symbol: str,
    exchange: str,
    start: date,
    end: date,
) -> Dict[str, float]:
    """Fetch daily adjusted closing prices for a symbol over a date range.

    Derives the Yahoo Finance ticker from the symbol and exchange code, then
    calls the Yahoo Finance v8 chart API with a daily interval.

    Args:
        symbol:   Stock ticker symbol (e.g. 'AAPL', 'IUSE').
        exchange: Exchange code from the data store (e.g. 'LON', 'AMS').
        start:    First date to include (inclusive).
        end:      Last date to include (inclusive).

    Returns:
        A dict mapping ISO date strings to adjusted closing prices.
        Returns an empty dict on failure.
    """
    ticker = yf_ticker(symbol, exchange)
    LOG.info("Fetching daily %s (%s)  %s → %s", ticker, exchange, start, end)

    period2_date = (
        date(end.year + 1, 1, 1) if end.month == 12 else date(end.year, end.month + 1, 1)
    )
    params = {
        "interval": "1d",
        "period1": _to_unix(start),
        "period2": _to_unix(period2_date),
    }

    try:
        response = requests.get(
            _CHART_URL.format(symbol=ticker),
            params=params,
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        timestamps, adj_closes = _parse_response(response.json())

        result: Dict[str, float] = {}
        for ts, price in zip(timestamps, adj_closes):
            if price is None:
                continue
            candle_date = datetime.fromtimestamp(ts, tz=timezone.utc).date()
            result[candle_date.isoformat()] = round(float(price), 4)

        LOG.info("Received %d daily closes for %s", len(result), ticker)
        return result
    except (requests.RequestException, KeyError, IndexError, TypeError) as exc:
        LOG.error("Failed to fetch daily data for %s: %s", ticker, exc)
        return {}


def fetch_fx_rate(from_ccy: str, to_ccy: str) -> Optional[Decimal]:
    """Fetch the current spot exchange rate from Yahoo Finance with caching and retry.

    Uses the daily chart endpoint (e.g. USDEUR=X) and returns the most recent
    non-None closing price. Results are cached for 5 minutes to reduce API calls.
    Implements retry logic with exponential backoff for network resilience.

    Returns Decimal("1") for same-currency pairs and None if all retries fail.
    """
    if from_ccy == to_ccy:
        return Decimal("1")

    # Check cache first
    cache_key = (from_ccy, to_ccy)
    if cache_key in _FX_CACHE:
        cached_rate, cached_time = _FX_CACHE[cache_key]
        if time.time() - cached_time < _FX_CACHE_TTL:
            return cached_rate

    # Retry logic: up to 3 attempts with exponential backoff
    max_retries = 3
    for attempt in range(max_retries):
        try:
            ticker = f"{from_ccy}{to_ccy}=X"
            params = {"interval": "1d", "range": "5d"}
            response = requests.get(
                _CHART_URL.format(symbol=ticker),
                params=params,
                headers=_HEADERS,
                timeout=_TIMEOUT,
            )
            response.raise_for_status()
            closes = (
                response.json()["chart"]["result"][0]
                ["indicators"]["quote"][0]["close"]
            )
            price = next((c for c in reversed(closes) if c is not None), None)
            if price is not None:
                rate = Decimal(str(round(price, 6)))
                _FX_CACHE[cache_key] = (rate, time.time())
                return rate
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as exc:
            if attempt < max_retries - 1:
                # Exponential backoff: 1s, 2s before final attempt
                wait_time = 2 ** attempt
                LOG.debug(
                    "FX rate fetch attempt %d/%d failed for %s→%s, retrying in %ds: %s",
                    attempt + 1,
                    max_retries,
                    from_ccy,
                    to_ccy,
                    wait_time,
                    exc,
                )
                time.sleep(wait_time)
            else:
                LOG.warning(
                    "FX rate fetch failed for %s→%s after %d attempts",
                    from_ccy,
                    to_ccy,
                    max_retries,
                )
    return None


def _fetch_raw(
    ticker: str,
    start: date,
    end: date,
) -> Tuple[Optional[List[int]], List[Optional[float]]]:
    """Call the Yahoo Finance chart API and return raw timestamp/close lists.

    Returns (None, []) on any error.
    """
    period2_date = date(end.year + 1, 1, 1) if end.month == 12 else date(end.year, end.month + 1, 1)
    params = {
        "interval": "1mo",
        "period1": _to_unix(date(start.year, start.month, 1)),
        "period2": _to_unix(period2_date),
    }
    try:
        response = requests.get(
            _CHART_URL.format(symbol=ticker),
            params=params,
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        timestamps, adj_closes = _parse_response(response.json())
        return timestamps, adj_closes
    except (requests.RequestException, KeyError, IndexError, TypeError) as exc:
        LOG.error("Failed to fetch data for %s: %s", ticker, exc)
        return None, []
