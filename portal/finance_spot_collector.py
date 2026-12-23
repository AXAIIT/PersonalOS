"""Unattended public Binance spot capture, independent of browser activity."""

import json
import logging
import shutil
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from time import monotonic

import requests
import websocket
from django.conf import settings

from . import finance, finance_spot_market as store
from .finance_archive_lock import exclusive

LOG = logging.getLogger(__name__)
CONFIG = "binance-spot-collector.json"
STREAM = "wss://data-stream.binance.vision/stream"
REST = "https://api.binance.com/api/v3/historicalTrades"
DEFAULT_SYMBOLS = finance.FAVORITES
MINIMUM_FREE = 20 * 1024**3


def validate_config(symbols, depth_limit, history_days=0):
    codes = tuple(dict.fromkeys(symbol.upper() for symbol in symbols))
    if not codes or len(codes) > 30 or any(not finance.valid_symbol(code) for code in codes):
        raise ValueError("Select between 1 and 30 valid spot symbols")
    if depth_limit not in (100, 500, 1000, 5000, 7500) or not 0 <= history_days <= 30:
        raise ValueError("Invalid depth limit or trade history days")
    return codes


_snapshot_lock = threading.Lock()
_snapshot_after = 0.0


def snapshot(symbol, depth_limit, stop):
    global _snapshot_after
    with _snapshot_lock:
        if stop.wait(max(0, _snapshot_after - monotonic())):
            raise RuntimeError("Capture stopped")
        _snapshot_after = monotonic() + 1
    params = {"symbol": symbol, "limit": depth_limit}
    url = finance.upstream_url("depth", params, "spot")
    try:
        response = finance.upstream_get(url, timeout=(5, 10), allow_redirects=False)
        if response.status_code in (418, 429):
            with _snapshot_lock:
                _snapshot_after = max(_snapshot_after, monotonic() + finance.delay_from(response))
        response.raise_for_status()
        return response.json()
    except requests.RequestException as primary_error:
        failed_response = getattr(primary_error, "response", None)
        status = failed_response.status_code if failed_response is not None else None
        if status not in (403, 451, 500, 502, 503, 504) and status is not None:
            raise
        LOG.warning("Binance data-only depth endpoint failed for %s; trying the public API endpoint: %s",
                    symbol, primary_error)

    fallback_url = url.replace(finance.SPOT, "https://api.binance.com", 1)
    response = finance.upstream_get(fallback_url, timeout=(5, 10), allow_redirects=False)
    if response.status_code in (418, 429):
        with _snapshot_lock:
            _snapshot_after = max(_snapshot_after, monotonic() + finance.delay_from(response))
    response.raise_for_status()
    LOG.info("Loaded Binance depth snapshot from public API endpoint for %s", symbol)
    return response.json()


class Capture:
    def __init__(self, db, symbol, depth_limit):
        self.db = db
        self.symbol = symbol
        self.depth_limit = depth_limit
        self.last_trade = store.last_trade(db, symbol)
        self.segment = self.sequence = None
        self.segment_day = None
        self.trades, self.gaps, self.updates = [], [], []
        self.last_flush = monotonic()

    def start_segment(self, stop, started):
        seed = snapshot(self.symbol, self.depth_limit, stop)
        captured = store.now_us()
        self.segment, self.sequence = store.start_book(self.db, self.symbol, seed, self.depth_limit,
                                                       started, captured)
        self.segment_day = captured // store.DAY_US

    def trade(self, event):
        row = store.websocket_trade(self.symbol, event)
        trade_id = row[1]
        if self.last_trade is not None and trade_id > self.last_trade + 1:
            self.gaps.append((self.symbol, self.last_trade + 1, trade_id - 1, store.now_us()))
        if self.last_trade is None or trade_id > self.last_trade:
            self.last_trade = trade_id
        self.trades.append(row)

    def depth(self, event, stop, started):
        first, final, event_us, body = store.book_update(self.symbol, event)
        received = store.now_us()
        if self.segment is None:
            self.start_segment(stop, started)
        elif event_us // store.DAY_US > self.segment_day:
            self.flush()
            self.start_segment(stop, store.now_us())
        if final <= self.sequence:
            return
        if first > self.sequence + 1:
            raise ValueError(f"Book update gap: expected {self.sequence + 1}, received {first}")
        self.updates.append((self.segment, final, first, event_us, received, store.pack(body)))
        self.sequence = final

    def flush(self):
        if not (self.trades or self.gaps or self.updates):
            return
        with self.db:
            self.db.executemany(store.TRADE_INSERT, self.trades)
            self.db.executemany("INSERT OR IGNORE INTO trade_gaps(symbol,first_id,last_id,detected_us) VALUES(?,?,?,?)", self.gaps)
            self.db.executemany("INSERT OR IGNORE INTO book_updates VALUES(?,?,?,?,?,?)", self.updates)
            if self.updates:
                latest = self.updates[-1]
                self.db.execute("UPDATE book_segments SET last_id=?,last_event_us=? WHERE id=?",
                                (latest[1], latest[3], self.segment))
        self.trades.clear()
        self.gaps.clear()
        self.updates.clear()
        self.last_flush = monotonic()

    def close(self, reason):
        self.flush()
        if self.segment is not None:
            store.finish_book(self.db, self.segment, reason)


def symbol_loop(stop, symbol, depth_limit):
    lower = symbol.lower()
    url = f"{STREAM}?streams={lower}@trade/{lower}@depth@100ms&timeUnit=MICROSECOND"
    delay = 1
    while not stop.is_set():
        reason, capture, ws = "stopped", None, None
        try:
            if shutil.disk_usage(settings.DATA_ROOT).free < MINIMUM_FREE:
                LOG.warning("Spot archive paused: less than 20 GiB free")
                stop.wait(300)
                continue
            with closing(store.connection()) as db:
                capture = Capture(db, symbol, depth_limit)
                started = store.now_us()
                try:
                    ws = websocket.create_connection(url, timeout=8)
                    ws.settimeout(2)
                    pulse = disk_check = monotonic()
                    LOG.info("Spot capture connected: %s", symbol)
                    while not stop.is_set():
                        try:
                            raw = ws.recv()
                        except websocket.WebSocketTimeoutException:
                            raw = None
                        if raw == "" or raw == b"":
                            raise RuntimeError("Binance closed stream")
                        if raw:
                            packet = json.loads(raw)
                            event = packet.get("data", {})
                            stream = packet.get("stream")
                            if stream == lower + "@trade":
                                capture.trade(event)
                            elif stream == lower + "@depth@100ms":
                                capture.depth(event, stop, started)
                            pulse = monotonic()
                        if monotonic() - capture.last_flush >= 1 or len(capture.trades) >= 2000:
                            capture.flush()
                        if monotonic() - pulse > 30:
                            raise RuntimeError("No market messages for 30 seconds")
                        if monotonic() - disk_check > 30:
                            disk_check = monotonic()
                            if shutil.disk_usage(settings.DATA_ROOT).free < MINIMUM_FREE:
                                raise RuntimeError("Insufficient disk space")
                        if store.now_us() - started > 30_000_000:
                            delay = 1
                except (OSError, ValueError, RuntimeError, requests.RequestException, websocket.WebSocketException) as exc:
                    reason = str(exc)
                    if not stop.is_set():
                        LOG.warning("Spot capture %s will reconnect: %s", symbol, reason)
                finally:
                    if ws is not None:
                        ws.close(timeout=1)
                    capture.close(reason)
        except Exception:
            LOG.exception("Spot recorder failed for %s", symbol)
        if stop.wait(delay):
            break
        delay = min(60, delay * 2)


def repair_small_trade_gaps(symbols):
    """Use public old-trade lookup for recent bounded gaps; keep large gaps explicit."""
    with closing(store.connection()) as db:
        for symbol in symbols:
            gaps = db.execute("""SELECT first_id,last_id FROM trade_gaps WHERE symbol=? AND resolved_us IS NULL
                AND last_id-first_id<10000 AND detected_us>=? ORDER BY detected_us LIMIT 10""",
                              (symbol, store.now_us() - 2 * store.DAY_US)).fetchall()
            for first, last in gaps:
                cursor = first
                while cursor <= last:
                    response = finance.upstream_get(REST, params={"symbol": symbol, "fromId": cursor,
                                                                   "limit": min(1000, last - cursor + 1)},
                                                    headers={"X-MBX-TIME-UNIT": "MICROSECOND"},
                                                    timeout=(5, 10), allow_redirects=False)
                    if response.status_code in (418, 429):
                        return
                    response.raise_for_status()
                    rows = [store.rest_trade(symbol, row) for row in response.json()]
                    if not rows or rows[0][1] != cursor:
                        break
                    rows = [row for row in rows if cursor <= row[1] <= last]
                    if not rows:
                        break
                    with db:
                        db.executemany(store.TRADE_IMPORT, rows)
                        store.resolve_trade_gaps(db, symbol, first, last)
                    cursor = rows[-1][1] + 1


def maintenance(stop, symbols, history_days):
    last_attempt = last_prune_day = None
    while not stop.wait(5):
        try:
            repair_small_trade_gaps(symbols)
            now = datetime.now(UTC)
            if history_days:
                if now.date() != last_prune_day:
                    cutoff = now.date() - timedelta(days=history_days - 1)
                    result = store.prune_before(cutoff)
                    LOG.info("Spot archive retention through UTC dates from %s: %s", cutoff, result)
                    if not result["deferred_active_segments"]:
                        last_prune_day = now.date()
            hour = (now.date(), now.hour)
            if history_days and hour != last_attempt and shutil.disk_usage(settings.DATA_ROOT).free >= MINIMUM_FREE:
                last_attempt = hour
                for symbol in symbols:
                    day = store.next_trade_day(symbol, now.date() - timedelta(days=history_days - 1))
                    while day < now.date():
                        if stop.is_set():
                            return
                        if shutil.disk_usage(settings.DATA_ROOT).free < MINIMUM_FREE:
                            break
                        try:
                            result = store.archive_trade_day(symbol, day)
                            LOG.info("Spot trade archive %s %s: %s (%s)", symbol, day, result["state"], result["count"])
                            if result["state"] not in {"saved", "reused"}:
                                break
                            day += timedelta(days=1)
                            store.advance_trade_day(symbol, day)
                        except Exception:
                            LOG.exception("Spot trade archive failed for %s %s", symbol, day)
                            break
        except Exception:
            LOG.exception("Spot historical trade maintenance failed")
        if stop.wait(300):
            return


def run(stop, symbols=DEFAULT_SYMBOLS, depth_limit=7500, history_days=0):
    symbols = validate_config(symbols, depth_limit, history_days)
    with exclusive("binance-spot-collector.lock"), closing(store.connection()):
        threads = [threading.Thread(target=symbol_loop, args=(stop, symbol, depth_limit), daemon=True,
                                    name=f"spot-{symbol}") for symbol in symbols]
        threads.append(threading.Thread(target=maintenance, args=(stop, symbols, history_days), daemon=True,
                                        name="spot-maintenance"))
        for thread in threads:
            thread.start()
        try:
            stop.wait()
        finally:
            stop.set()
            for thread in threads:
                thread.join(timeout=15)


def configured_worker(stop):
    """A local profile opts in through its own non-secret config file."""
    path = settings.DATA_ROOT / CONFIG
    if not path.is_file():
        return
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        if config.get("enabled") is True:
            run(stop, config["symbols"], config.get("depthLimit", 7500), config.get("tradeHistoryDays", 1))
    except Exception:
        LOG.exception("Spot recorder configuration or startup failed")
