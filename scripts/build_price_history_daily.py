"""Build and maintain a cache of daily stock prices.

Reads assets from the data store, determines the oldest purchase date per
symbol, and fetches daily closing prices from Yahoo Finance for every
day since that date. Results are stored in data/cache/price_cache_daily.json.

The cache is only refreshed when:
  - A new symbol appears that has no cached data.
  - An earlier purchase date is found for an existing symbol.
  - New calendar days have passed since the last fetch.
"""
# pylint: disable=duplicate-code

import json
import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from mymoney.data_store import DataStore
from mymoney.models import Asset
from mymoney.price_fetcher import fetch_daily_closes, yf_ticker

logging.basicConfig(level=logging.WARNING)
LOG = logging.getLogger(__name__)
CONSOLE = Console()

CACHE_PATH = Path("data/cache/price_cache_daily.json")


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------

def load_cache() -> dict:
    """Load the daily price cache from disk, returning an empty dict if absent or corrupted.

    If the cache file is corrupted (invalid JSON), it is backed up with a .corrupted
    suffix and an empty dict is returned, allowing the cache to be rebuilt from scratch.
    """
    if not CACHE_PATH.exists():
        return {}

    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as cache_file:
            return json.load(cache_file)
    except json.JSONDecodeError as e:
        # Backup corrupted file
        corrupted_path = CACHE_PATH.with_suffix(".json.corrupted")
        try:
            CACHE_PATH.rename(corrupted_path)
            LOG.warning(
                "Price cache corrupted at line %d, column %d. "
                "Backed up to %s and rebuilding cache.",
                e.lineno,
                e.colno,
                corrupted_path,
            )
        except OSError as backup_error:
            LOG.warning(
                "Price cache corrupted and backup failed: %s. "
                "Cache will be rebuilt but the corrupted file could not be backed up.",
                backup_error,
            )
        return {}
    except (IOError, OSError) as e:
        LOG.warning("Failed to read price cache: %s. Cache will be rebuilt.", e)
        return {}


def save_cache(cache: dict) -> None:
    """Persist the daily price cache to disk."""
    with open(CACHE_PATH, "w", encoding="utf-8") as cache_file:
        json.dump(cache, cache_file, indent=2)


# ---------------------------------------------------------------------------
# Asset grouping
# ---------------------------------------------------------------------------

def oldest_purchase_per_symbol(assets: List[Asset]) -> Dict[str, Tuple[date, str]]:
    """Return symbol -> (earliest purchase date, exchange) across all assets.

    When the same symbol appears with the same exchange on multiple rows,
    the row with the earliest date wins.
    """
    result: Dict[str, Tuple[date, str]] = {}
    for asset in assets:
        if asset.symbol not in result or asset.date < result[asset.symbol][0]:
            result[asset.symbol] = (asset.date, asset.exchange)
    return result


# ---------------------------------------------------------------------------
# Cache invalidation
# ---------------------------------------------------------------------------

def get_fetch_range(
    symbol: str,
    oldest_purchase: date,
    cache: dict,
) -> Optional[Tuple[date, date]]:
    """Determine the date range to fetch for a symbol, or None if cache is current.

    Returns:
        (start, end) dates to fetch, or None when no fetch is required.
    """
    today = date.today()

    if symbol not in cache:
        return oldest_purchase, today

    entry = cache[symbol]
    cached_first = date.fromisoformat(entry["first_purchase"])

    if oldest_purchase < cached_first:
        return oldest_purchase, today

    dates = entry.get("dates", {})
    if not dates:
        return oldest_purchase, today

    latest_cached = date.fromisoformat(max(dates.keys()))
    if latest_cached < today:
        return (latest_cached + timedelta(days=1)), today

    return None


# ---------------------------------------------------------------------------
# Per-symbol update
# ---------------------------------------------------------------------------

def update_symbol(
    symbol: str,
    oldest_purchase: date,
    exchange: str,
    cache: dict,
) -> int:
    """Fetch and merge daily price data for one symbol.

    Clears the cache entry and re-fetches from scratch if the Yahoo Finance
    ticker has changed (e.g. exchange code was corrected).

    Returns the number of new daily prices added.
    """
    ticker = yf_ticker(symbol, exchange)

    # If the YF ticker has changed, wipe the stale cache entry
    if symbol in cache and cache[symbol].get("yf_ticker") != ticker:
        LOG.info("YF ticker changed for %s — clearing cache", symbol)
        del cache[symbol]

    fetch_range = get_fetch_range(symbol, oldest_purchase, cache)
    if fetch_range is None:
        return 0

    fetch_from, fetch_to = fetch_range
    prices = fetch_daily_closes(symbol, exchange, fetch_from, fetch_to)

    if symbol not in cache:
        cache[symbol] = {
            "yf_ticker": ticker,
            "first_purchase": oldest_purchase.isoformat(),
            "dates": {},
        }

    cached_first = date.fromisoformat(cache[symbol]["first_purchase"])
    if oldest_purchase < cached_first:
        cache[symbol]["first_purchase"] = oldest_purchase.isoformat()
        cache[symbol]["dates"] = {}

    cache[symbol]["yf_ticker"] = ticker
    cache[symbol]["dates"].update(prices)
    return len(prices)


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------

def _build_summary_table(
    symbols: Dict[str, Tuple[date, str]],
    results: Dict[str, int],
) -> Table:
    """Build a Rich summary table of what was fetched."""
    table = Table(
        title="Daily Price Update",
        box=box.ROUNDED,
        border_style="blue",
        header_style="bold blue",
        show_lines=True,
    )
    table.add_column("Symbol", style="bold cyan", width=8)
    table.add_column("YF Ticker", style="cyan", width=10)
    table.add_column("First Purchase", style="dim", width=14)
    table.add_column("Prices Fetched", justify="right", style="yellow", width=14)
    table.add_column("Status", width=16)

    for symbol, (first_date, exchange) in symbols.items():
        ticker = yf_ticker(symbol, exchange)
        fetched = results.get(symbol, 0)
        status = "[green]Updated[/green]" if fetched else "[dim]Up to date[/dim]"
        table.add_row(symbol, ticker, first_date.isoformat(), str(fetched), status)

    return table


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Load assets, refresh the daily price cache where needed, and display a summary."""
    CONSOLE.print(Panel(
        "[bold green]Daily Price History Builder[/bold green]",
        subtitle="MyMoneyManager",
        border_style="green",
    ))

    store = DataStore()
    assets = store.load_all()

    if not assets:
        CONSOLE.print("[yellow]No assets found in data store.[/yellow]")
        return

    symbols = oldest_purchase_per_symbol(assets)
    cache = load_cache()
    results: Dict[str, int] = {}

    CONSOLE.print(f"\nChecking [bold]{len(symbols)}[/bold] symbol(s) for daily prices...\n")

    for symbol, (oldest_date, exchange) in symbols.items():
        ticker = yf_ticker(symbol, exchange)
        fetch_range = get_fetch_range(symbol, oldest_date, cache)

        if fetch_range is None and cache.get(symbol, {}).get("yf_ticker") == ticker:
            CONSOLE.print(f"  [dim]{ticker}[/dim]  cache is current")
            results[symbol] = 0
        else:
            start = fetch_range[0] if fetch_range else oldest_date
            CONSOLE.print(
                f"  [cyan]{ticker}[/cyan]  fetching {start} → {date.today()} ..."
            )
            prices_added = update_symbol(symbol, oldest_date, exchange, cache)
            results[symbol] = prices_added
            if prices_added:
                CONSOLE.print(
                    f"  [green]{ticker}[/green]  {prices_added} price(s) added"
                )
            else:
                CONSOLE.print(
                    f"  [yellow]{ticker}[/yellow]  fetch returned no data"
                )
        save_cache(cache)

    CONSOLE.print()
    CONSOLE.print(_build_summary_table(symbols, results))
    CONSOLE.print(f"\n[dim]Cache saved → {CACHE_PATH}[/dim]\n")


if __name__ == "__main__":
    main()
