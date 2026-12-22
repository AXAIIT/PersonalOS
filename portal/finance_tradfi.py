"""Original-market instruments and read-only access to their local archives."""

import json
import os
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.http import Http404

from .finance_admission import admitted_instruments, load_evidence
from . import finance_hk_names, finance_hk_roster, finance_us_labels, finance_us_names, finance_us_roster
from .finance_history import DAY, bucket_start
from .finance_tradfi_order import ranked_symbols


BASE_INSTRUMENTS = json.loads(Path(__file__).with_name("finance_tradfi_instruments.json").read_text(encoding="utf-8"))
def local_rosters(*, profile, https_host, data_root, authorized, project_data=None):
    """Do not bundle, publish, or sync separately authorized source data."""
    if profile not in {"local", "test"} or https_host:
        return {}, None

    def load_local(filename, loader, fallback):
        # Both loopback profiles can read the shared input without moving it.
        # Per-profile database, assets and credentials are never read here.
        shared_roots = ([project_data] if project_data is not None else [])
        if data_root.name == profile:
            shared_roots.append(data_root.parent)
        for root in dict.fromkeys(shared_roots):
            shared_snapshot = root / filename
            if shared_snapshot.is_file():
                return loader(shared_snapshot)
        return loader(data_root / filename) if authorized else fallback

    return (load_local("finance_binance_hk_roster.json", finance_hk_roster.load_roster, {}),
            load_local("finance_binance_us_roster.json", finance_us_roster.load_roster, None))


_HK_INPUT, _US_INPUT = local_rosters(profile=settings.PROFILE, https_host=settings.HTTPS_HOST,
                                   data_root=settings.DATA_ROOT, project_data=settings.TRADFI_PROJECT_DATA,
                                   authorized=os.getenv("PERSONALOS_TRADFI_AUTHORIZED_SNAPSHOTS") == "1")
_INSTRUMENTS_WITH_HK, HK_ROSTER = finance_hk_roster.overlay_registry(BASE_INSTRUMENTS, _HK_INPUT)
INSTRUMENTS, US_ROSTER_CODES = finance_us_roster.apply_roster(_INSTRUMENTS_WITH_HK, _US_INPUT)
DIRECT_EVIDENCE = load_evidence()
ALIASES = {alias: code for code, row in INSTRUMENTS.items() for alias in row.get("legacy", [])}
for code, entry in HK_ROSTER.items():
    raw_code = entry["exchangeCode"]
    if raw_code not in INSTRUMENTS:
        ALIASES.setdefault(raw_code, code)
STOCK_GROUPS = {"美股", "中国内地股票", "港股", "韩国股票", "台湾股票"}
SECURITY_SOURCES = {
    "finance.yahoo.com", "www.nasdaq.com", "quote.eastmoney.com", "kind.krx.co.kr",
    "finmind.github.io", "www.twse.com.tw", "trading-commodity.com", "eodhd.com",
    "www.dolthub.com", "aikstockdata.com",
}
YAHOO_MARKET_SUFFIX = {
    "America/New_York": "", "Asia/Hong_Kong": ".HK", "Asia/Seoul": ".KS",
    "Asia/Shanghai": ".SS", "Asia/Taipei": ".TW",
}
ARCHIVE = "tradfi-original.sqlite3"
DAILY_PERIODS = {"1d", "1w", "1M", "3M"}
INTRADAY_PERIODS = {"1m", "5m", "15m", "30m", "1h"}
PERIODS = DAILY_PERIODS | INTRADAY_PERIODS
STORED_PERIODS = INTRADAY_PERIODS | {"1d"}
ARCHIVE_ID_FIELDS = ("venue", "group", "currency", "timezone")
# Exchange announcements / SEC filings verify the beginning of the current
# security (or current classification), not the first use of the ticker.
IDENTITY_TRANSITIONS = {
    "AACI": ("NASDAQ", "stock", r"armada acquisition corp\.?\s*iii\b", "2026-03-27",
             "https://www.sec.gov/Archives/edgar/data/2092897/000119312526108609/d109662dex991.htm"),
    "AVRX": ("NASDAQ", "stock", r"\bavere therapeutics\b", "2026-12-14",
             "https://www.nasdaqtrader.com/TraderNews.aspx?id=eca2026-933"),
    "BIP": ("NYSE", "stock", r"\bbrookfield infrastructure partners inc\.?\s+class a\b", "2026-11-23",
            "https://www.sec.gov/Archives/edgar/data/2155396/000117184326007581/exh_991.htm"),
    "DXR": ("NASDAQ", "stock", r"\bdaxor\b", "2026-12-01",
            "https://www.sec.gov/files/rules/icdereg/2026/ic-36416.pdf"),
    "TBIT": ("Cboe BZX", "etf", r"21shares", "2026-12-15",
             "https://www.sec.gov/Archives/edgar/data/1869699/000121390026129288/ea0315308-8k_21shares.htm"),
}
TABLES = (
    """CREATE TABLE series (
        symbol TEXT NOT NULL, period TEXT NOT NULL, metadata TEXT NOT NULL,
        PRIMARY KEY (symbol, period)
    ) WITHOUT ROWID""",
    """CREATE TABLE bars (
        symbol TEXT NOT NULL, period TEXT NOT NULL, opened INTEGER NOT NULL,
        open TEXT, high TEXT, low TEXT, close TEXT NOT NULL, volume TEXT,
        PRIMARY KEY (symbol, period, opened),
        FOREIGN KEY (symbol, period) REFERENCES series(symbol, period)
    ) WITHOUT ROWID""",
)


def resolve(symbol, *, redirect_legacy=False):
    code = symbol.upper()
    if redirect_legacy:
        code = ALIASES.get(code, code)
    if code not in INSTRUMENTS:
        raise Http404
    return code


def asset_type(instrument):
    if instrument["group"] == "ETF":
        return "etf"
    if instrument["group"] in STOCK_GROUPS:
        return "stock"
    return finance_hk_roster.HK_ASSET_TYPES.get(instrument["group"])


def transition_floor(symbol, entry):
    spec = IDENTITY_TRANSITIONS.get(symbol)
    if spec and ((entry["venue"], asset_type(entry), entry["currency"], entry["timezone"])
                 == (*spec[:2], "USD", "America/New_York") and re.search(spec[2], entry["name"], re.I)):
        return {"since": spec[3], "url": spec[4]}
    return None


def archive_identity(symbol):
    entry = INSTRUMENTS[symbol]
    old = BASE_INSTRUMENTS.get(symbol)
    # UI translations are not alternate ticker identities. Prefer the
    # compiled identity of the original listing where it is still compatible.
    source = old if old and all(old.get(key) == entry.get(key) for key in ARCHIVE_ID_FIELDS) else entry
    return {"symbol": symbol, "name": source["name"], **{field: source[field] for field in ARCHIVE_ID_FIELDS}}


def accepts_archive_identity(symbol, coverage, *, reused=False):
    entry = INSTRUMENTS[symbol]
    stored = coverage.get("archiveIdentity")
    if stored is not None and stored != archive_identity(symbol):
        return False
    if stored is None:
        original = BASE_INSTRUMENTS.get(symbol)
        floor = transition_floor(symbol, entry)
        # Old archives predate the identity field. Accept exact compiled
        # originals, or exact URLs for known current corporate transitions.
        if not original or any(original.get(key) != entry.get(key) for key in ARCHIVE_ID_FIELDS):
            url = urlsplit(coverage.get("url", ""))
            exact = url.hostname in {"finance.yahoo.com", "www.nasdaq.com"}
            if not exact or (not floor and (reused or symbol in IDENTITY_TRANSITIONS)):
                return False
    return True


def accepts_series(symbol, coverage):
    if symbol in finance_us_roster.QUALIFIED_COLLISIONS:
        # The reviewed identity enables discovery, not a verified price series.
        # In particular never display an old oil archive under an equity ID.
        return False
    instrument = INSTRUMENTS[symbol]
    category = asset_type(instrument)
    if not category:
        return True
    url = urlsplit(coverage.get("url", ""))
    if (coverage.get("kind") != "ohlcv" or coverage.get("unit") != instrument["currency"]
            or coverage.get("priceType", "exchange_trade") != "exchange_trade"
            or url.scheme != "https" or url.hostname not in SECURITY_SOURCES):
        return False
    if url.hostname == "finance.yahoo.com":
        ticker = symbol.replace(".", "-") + YAHOO_MARKET_SUFFIX[instrument["timezone"]]
        return url.path.upper().startswith(f"/QUOTE/{ticker}/")
    if url.hostname == "www.nasdaq.com":
        section = "etf" if category == "etf" else "stocks"
        expected = f"/market-activity/{section}/{symbol.lower()}"
        return url.path.lower().rstrip("/") == expected or url.path.lower().startswith(expected + "/")
    return True


def archive_path():
    return settings.DATA_ROOT / ARCHIVE


def read_connection(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def archive_revision(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _archive_rows(path, symbol=None, *, reused=False):
    if symbol in finance_us_roster.QUALIFIED_COLLISIONS or not path.is_file():
        return {}
    if reused and (path.is_symlink() or path.parent.is_symlink() or path.parent.is_junction()):
        return {}
    clause, values = (" WHERE symbol=?", (symbol,)) if symbol else ("", ())
    rows = {}
    try:
        generation = archive_revision(path)
        with closing(read_connection(path)) as db:
            # A provider-licensed supplement must not become shared by
            # renaming the file. The original archive uses SQLite app ID zero.
            if db.execute("PRAGMA application_id").fetchone() != (0,):
                return {}
            for code, period, metadata in db.execute("SELECT symbol, period, metadata FROM series" + clause, values):
                if (code not in INSTRUMENTS or period not in STORED_PERIODS
                        or code in finance_us_roster.QUALIFIED_COLLISIONS):
                    continue
                try:
                    data = json.loads(metadata)
                    coverage, ticker = data["coverage"], data["ticker"]
                    if not accepts_series(code, coverage) or not accepts_archive_identity(code, coverage, reused=reused):
                        continue
                    first, last = coverage["first"], coverage["last"]
                    if (type(first) is not int or type(last) is not int or first > last
                            or type(coverage["rows"]) is not int or coverage["rows"] <= 0
                            or ticker["time"] != last or not isinstance(coverage["basis"], str)):
                        continue
                    entry = INSTRUMENTS[code]
                    cutoff = transition_floor(code, entry)
                    if code in IDENTITY_TRANSITIONS and cutoff is None:
                        continue
                    floors = [v for v in (entry.get("listed"), cutoff and cutoff["since"]) if v]
                    if reused or floors or period == "1d":
                        filters = (code, period)
                        upper = db.execute("SELECT opened, close, open FROM bars WHERE symbol=? AND period=? ORDER BY opened DESC LIMIT 1",
                                           filters).fetchone()
                        if period == "1d" and upper and upper[0] == last and Decimal(upper[1]) == Decimal(ticker["price"]):
                            data = {**data, "ticker": {**ticker, "sessionOpen": upper[2]}}
                    if reused or floors:
                        lower = db.execute("SELECT opened FROM bars WHERE symbol=? AND period=? ORDER BY opened LIMIT 1",
                                           filters).fetchone()
                        if (lower != (first,) or not upper or upper[0] != last
                                or Decimal(upper[1]) != Decimal(ticker["price"])):
                            continue
                    if floors and first < int(datetime.fromisoformat(max(floors)).replace(tzinfo=UTC).timestamp() * 1000):
                        continue
                    if reused:
                        data = {**data, "coverage": {**coverage, "reusedArchive": True}, "_archive": path}
                    rows[code, period] = {**data, "_revision": generation}
                except (ValueError, TypeError, AttributeError, KeyError, ArithmeticError, OverflowError):
                    # One broken row must not hide other valid series.
                    continue
    except (OSError, sqlite3.Error):
        return {}
    try:
        return rows if archive_revision(path) == generation else {}
    except OSError:
        return {}


def series_rows(symbol=None):
    return _archive_rows(archive_path(), symbol)


def reuse_roots():
    if settings.PROFILE not in {"local", "test"} or settings.HTTPS_HOST:
        return []
    profile = settings.DATA_ROOT
    roots = [settings.TRADFI_PROJECT_DATA]
    if profile.name == settings.PROFILE:
        roots.append(profile.parent)
        if settings.PROFILE == "test" and os.getenv("PERSONALOS_TRADFI_REUSE_FORMAL_ARCHIVE") == "1":
            roots.append(profile.parent / "local")
    return list(dict.fromkeys(root for root in roots if root != profile))


def original_preview_series(symbol=None, *, local_preview=False, available=None, periods=None):
    result = dict(series_rows(symbol) if available is None else available)
    if local_preview:
        for root in reuse_roots():
            if symbol and periods and all((symbol, period) in result for period in periods):
                break
            for key, row in _archive_rows(root / ARCHIVE, symbol, reused=True).items():
                result.setdefault(key, row)
    return result


def instrument_names(symbol, entry, *, local_preview=False, release_preview=False, local_labels=None, hk_labels=None):
    if (entry.get("venue"), entry.get("currency"), entry.get("timezone")) == (
            "HKEX", "HKD", "Asia/Hong_Kong"):
        if hk_labels is None:
            hk_labels = finance_hk_names.load_labels() if local_preview or release_preview else {}
        return finance_hk_names.metadata(symbol, entry, roster=HK_ROSTER, labels=hk_labels)
    if local_labels is None:
        if local_preview:
            local_labels = finance_us_labels.owner_labels()
        elif release_preview:
            local_labels = finance_us_labels.release_labels()
    return finance_us_names.metadata(symbol, entry, bundled=BASE_INSTRUMENTS.get(symbol),
                                     roster=_US_INPUT, local_labels=local_labels if (local_preview or release_preview) else None)


def instrument(symbol, available, *, stored_periods=None, local_preview=False, release_preview=False,
               local_labels=None, hk_labels=None):
    entry = INSTRUMENTS[symbol]
    daily = available.get((symbol, "1d"), {})
    periods = (list(stored_periods) if stored_periods is not None else
               [period for code, period in available if code == symbol])
    if daily:
        periods += ["1w", "1M", "3M"]
    names = instrument_names(symbol, entry, local_preview=local_preview, release_preview=release_preview,
                             local_labels=local_labels, hk_labels=hk_labels)
    return {key: value for key, value in entry.items() if key != "legacy"} | names | {
        "symbol": symbol, "base": entry.get("displaySymbol", symbol), "periods": periods,
        "coverage": daily.get("coverage"),
        "assetType": asset_type(entry),
    }


def visible_catalog():
    # Filter only discovery; the historical registry and all original aliases
    # remain available for direct bookmarks and read-only archive access.
    # The official HK parameter snapshot supersedes old one-off research rows.
    direct = admitted_instruments(BASE_INSTRUMENTS, DIRECT_EVIDENCE)
    if US_ROSTER_CODES is not None:
        direct = {code: row for code, row in direct.items() if row["timezone"] != "America/New_York"}
        direct.update((code, row) for code, row in INSTRUMENTS.items() if code in US_ROSTER_CODES)
    if HK_ROSTER:
        direct = {code: row for code, row in direct.items() if row["venue"] != "HKEX"} | HK_ROSTER
    return direct


def directory_order(visible):
    return ranked_symbols(visible, _US_INPUT)


def preview_series(symbol=None, *, local_preview=False, visible=None, include_bars=False):
    available = original_preview_series(symbol, local_preview=local_preview)
    if local_preview and (not symbol or (symbol, "1d") not in available):
        from . import finance_tradfi_supplement as supplement
        for key, row in supplement.series_rows(symbol, visible=visible, include_bars=include_bars).items():
            available.setdefault(key, row)
    return available


def market_data(catalog_only=False, *, local_preview=False, release_preview=False):
    visible = visible_catalog()
    available = preview_series(local_preview=local_preview, visible=visible)
    # Index once: a large roster must not scan all historical series per row.
    periods = defaultdict(list)
    for code, period in available:
        periods[code].append(period)
    # Integer-like HK keys are re-enumerated by browsers; JSON object order
    # alone cannot express the public directory's presentation order.
    local_labels = (finance_us_labels.owner_labels() if local_preview else
                    finance_us_labels.release_labels() if release_preview else None)
    hk_labels = finance_hk_names.load_labels() if local_preview or release_preview else {}
    pairs = {symbol: instrument(symbol, available, stored_periods=periods.get(symbol, ()),
                                local_preview=local_preview, release_preview=release_preview,
                                local_labels=local_labels, hk_labels=hk_labels) | order
             for symbol, order in directory_order(visible).items()}
    prices = {code: row["ticker"] for (code, period), row in available.items() if period == "1d" and code in pairs}
    if HK_ROSTER:
        coverage = "reviewed_us_and_hk_parameters" if US_ROSTER_CODES is not None else "hk_parameters"
    else:
        coverage = "limited_documented_evidence"
    return {"catalog": {"state": "ok", "data": pairs, "coverage": coverage,
                        "currentTradabilityVerified": False}, "ticker": (
        None if catalog_only else {"state": "ok", "data": prices}), "favorites": []}


def actual_period(interval):
    return "1d" if interval in DAILY_PERIODS else interval


def aggregate(rows, interval):
    groups = defaultdict(list)
    for row in rows:
        if interval == "1w":
            weekday = datetime.fromtimestamp(row[0] / 1000, UTC).weekday()
            start = row[0] - weekday * DAY
        else:
            start = bucket_start(row[0], interval)
        groups[start].append(row)
    result = []
    for opened, bars in groups.items():
        first, last = bars[0], bars[-1]
        if first[1] is None:
            result.append([opened, None, None, None, last[4], None])
            continue
        volume = None
        if all(bar[5] is not None for bar in bars):
            volume = str(sum(Decimal(bar[5]) for bar in bars))
        result.append([opened, first[1], max((bar[2] for bar in bars), key=Decimal),
                       min((bar[3] for bar in bars), key=Decimal), last[4], volume])
    return result


def bars(symbol, interval, *, before=None, limit=301, archive=None):
    if symbol in finance_us_roster.QUALIFIED_COLLISIONS:
        return []
    period = actual_period(interval)
    bounds = " AND opened < ?" if before is not None else ""
    filters = (symbol, period, before) if before is not None else (symbol, period)
    with closing(read_connection(archive or archive_path())) as db:
        sql = ("SELECT opened, open, high, low, close, volume FROM bars "
               "WHERE symbol=? AND period=?" + bounds)
        if period == interval:
            rows = db.execute(sql + " ORDER BY opened DESC LIMIT ?", (*filters, limit)).fetchall()
            return list(reversed(rows))
        rows = db.execute(sql + " ORDER BY opened", filters).fetchall()
    return aggregate(rows, interval)[-limit:]


def history_series_token(symbol, interval, current):
    # A chart and its older pages must come from one whole original series,
    # even if the operator changes archive precedence while it is open.
    path = current.get("_archive", archive_path())
    descriptor = [symbol, actual_period(interval), str(path), current.get("_revision"),
                  current.get("storedAt"), current["coverage"]]
    return sha256(json.dumps(descriptor, sort_keys=True).encode()).hexdigest()


def chart_rows(symbol, interval, current, *, before=None, limit=301):
    if "_bars" not in current:
        path = current.get("_archive", archive_path())
        generation = current.get("_revision")
        try:
            if archive_revision(path) != generation:
                return None
            rows = bars(symbol, interval, before=before, limit=limit, archive=path)
            return rows if archive_revision(path) == generation else None
        except (OSError, sqlite3.Error):
            return None
    rows = [row for row in current["_bars"] if before is None or row[0] < before]
    return (rows if interval == "1d" else aggregate(rows, interval))[-limit:]

def chart_data(symbol, interval, *, local_preview=False, release_preview=False):
    available = preview_series(symbol, local_preview=local_preview, include_bars=True)
    pair = instrument(symbol, available, local_preview=local_preview, release_preview=release_preview)
    daily = available.get((symbol, "1d"), {})
    current = available.get((symbol, actual_period(interval)))
    result = {"pair": pair, "interval": interval, "ticker": {"state": "ok", "data": daily.get("ticker")}}
    rows = chart_rows(symbol, interval, current) if current else None
    if not rows:
        result["candles"] = {"state": "unavailable", "data": None}
    else:
        result["candles"] = {**current["coverage"], "state": "ok", "cache": "local",
                             "historySeries": history_series_token(symbol, interval, current),
                             "data": rows[-300:], "more": len(rows) > 300}
    return result


def statistics_data(symbol, *, local_preview=False):
    available = preview_series(symbol, local_preview=local_preview, include_bars=True)
    daily = available.get((symbol, "1d"))
    rows = chart_rows(symbol, "1d", daily, limit=400) if daily else None
    return {"rows": rows or [], "source": daily["coverage"].get("source") if rows else None}


def history_data(symbol, interval, before, *, local_preview=False, history_series=None):
    available = preview_series(symbol, local_preview=local_preview, include_bars=True)
    current = available.get((symbol, actual_period(interval)))
    if not current or history_series is not None and history_series != history_series_token(symbol, interval, current):
        return None
    rows = chart_rows(symbol, interval, current, before=before, limit=901)
    if rows is None:
        return None
    more = len(rows) > 900
    rows = rows[-900:]
    return {"state": "ok", "cache": "local", "earliest": current["coverage"]["first"],
            "data": rows, "nextBefore": rows[0][0] if more else None}
