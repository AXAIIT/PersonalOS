"""Publish validated original-market archives to the selected PersonalOS profile."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from django.core.management.base import BaseCommand, CommandError

from portal import finance_tradfi as tradfi


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dated(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp() * 1000)


class Importer:
    def __init__(self, root, db):
        self.root, self.db = root, db
        self.coverage = {}

    def add(self, symbol, rows, source, url, basis, *, kind="ohlcv", period="1d", gaps=(), unit=None,
            hashes=(), price_type=None):
        if symbol not in tradfi.INSTRUMENTS or not rows:
            return
        if urlsplit(url).scheme != "https" or period not in tradfi.PERIODS:
            raise ValueError(f"Invalid source or period for {symbol}")
        if period in tradfi.DAILY_PERIODS and period != "1d":
            raise ValueError("Store daily inputs and derive higher periods on read")
        identity = tradfi.INSTRUMENTS[symbol]
        price_type = price_type or ("exchange_trade" if tradfi.asset_type(identity) else kind)
        provenance = {"source": source, "url": url, "unit": unit or identity["currency"],
                      "kind": kind, "priceType": price_type}
        if not tradfi.accepts_series(symbol, provenance):
            raise ValueError(f"Invalid exchange trading series for {symbol}: {source}")
        cutoff = tradfi.transition_floor(symbol, identity)
        if symbol in tradfi.IDENTITY_TRANSITIONS and cutoff is None:
            raise ValueError(f"Unverified current security identity for {symbol}")
        dates = [value for value in (identity.get("listed"), cutoff and cutoff["since"]) if value]
        listing = dated(max(dates)) if dates else 0
        checked = []
        previous = -1
        for stamp, opening, high, low, close, volume in rows:
            opened = dated(stamp) if period == "1d" else int(stamp)
            prices = [Decimal(str(value)) if value is not None else None for value in (opening, high, low, close)]
            o, h, l, c = prices
            amount = Decimal(str(volume)) if volume is not None else None
            if opened <= previous or opened < listing or c is None or not c.is_finite():
                raise ValueError(f"Invalid timestamp or close for {symbol} {stamp}")
            if kind == "reference":
                if any(value is not None for value in (o, h, l, amount)):
                    raise ValueError(f"Invalid reference observation for {symbol} {stamp}")
            elif (kind not in {"ohlcv", "quote"} or any(value is None or not value.is_finite() for value in prices)
                  or not 0 < l <= min(o, c) <= max(o, c) <= h
                  or (kind == "quote" and amount is not None)
                  or (amount is not None and (not amount.is_finite() or amount < 0))):
                raise ValueError(f"Invalid original-market OHLCV for {symbol} {stamp}")
            checked.append((opened, *[str(value) if value is not None else None for value in (*prices, amount)]))
            previous = opened
        first, last = checked[0], checked[-1]
        prior = Decimal(checked[-2][4]) if len(checked) > 1 else None
        change = (Decimal(last[4]) / prior - 1) * 100 if prior is not None and prior > 0 else None
        num_gaps = len(gaps) if gaps is not None else None
        cover = {**provenance, "archiveIdentity": tradfi.archive_identity(symbol), "basis": basis,
                 "first": first[0], "last": last[0], "rows": len(checked), "gaps": num_gaps,
                 "missingVolume": sum(row[5] is None for row in checked) if kind == "ohlcv" else None}
        if hashes:
            cover["rawSha256"] = hashes
        ticker = {"price": last[4], "high": last[2], "low": last[3], "value": last[5], "time": last[0],
                  "change": str(change.quantize(Decimal(".01"))) if change is not None else None}
        self.db.execute("DELETE FROM bars WHERE symbol=? AND period=?", (symbol, period))
        self.db.execute("INSERT OR REPLACE INTO series VALUES (?,?,?)",
                        (symbol, period, json.dumps({"coverage": cover, "ticker": ticker}, ensure_ascii=False)))
        self.db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?,?,?)",
                            ((symbol, period, *row) for row in checked))
        self.coverage[symbol, period] = cover

    def dolthub(self):
        path = self.root / "dolthub-us-2026-12-10"
        if not (path / "manifest.json").is_file():
            return
        manifest = read(path / "manifest.json")
        with closing(tradfi.read_connection(path / "us-original-daily-verified.sqlite3")) as db:
            for symbol, meta in manifest["coverage"].items():
                irregular = set(meta.get("calendar_extra", []))
                rows = [row for row in db.execute("SELECT day,open,high,low,close,volume FROM bar WHERE symbol=? ORDER BY day",
                                                  (symbol,)) if row[0] not in irregular]
                self.add(symbol, rows, "DoltHub 公开日线", manifest["source"], "来源提供的 OHLCV · 复权口径待核验",
                         gaps=meta["calendar_gaps"])

    def etfs(self):
        path = self.root / "trading-commodity-etfs-2026-12-10"
        if (path / "manifest.json").is_file():
            with closing(tradfi.read_connection(path / "etf-history.sqlite3")) as db:
                for meta in read(path / "manifest.json")["coverage"]:
                    rows = db.execute("SELECT day,open,high,low,close,volume FROM bar WHERE symbol=? ORDER BY day",
                                      (meta["symbol"],)).fetchall()
                    self.add(meta["symbol"], rows, "Trading-Commodity", meta["url"], "拆股调整 · 不含分红复权",
                             gaps=meta["missing_days"])
        qqq = self.root / "qqq-full-trading-commodity-2026-12-10"
        if (qqq / "manifest.json").is_file():
            meta = read(qqq / "manifest.json")
            with closing(tradfi.read_connection(qqq / "qqq-history.sqlite3")) as db:
                rows = db.execute("SELECT date,open,high,low,close,volume FROM bars ORDER BY date").fetchall()
            basis = "拆股调整 · 不含分红复权"
            if meta.get("unresolved_cross_source_close_review"):
                basis += " · 2018-11-01 收盘价存在跨源差异"
            self.add("QQQ", rows, "Trading-Commodity", meta["source"], basis, gaps=meta["calendar_missing"])

    def original_samples(self):
        path = self.root / "2026-12-10" / "market-history.sqlite3"
        if not path.is_file():
            return
        with closing(tradfi.read_connection(path)) as db:
            series = "eodhd-tsla-us-1d"
            meta = db.execute("SELECT manifest_json FROM series WHERE series_id=?", (series,)).fetchone()
            if meta:
                record = json.loads(meta[0])
                rows = db.execute("""SELECT date,open_raw,high_raw,low_raw,close_raw,volume FROM observations
                                   WHERE series_id=? ORDER BY date""", (series,)).fetchall()
                self.add("TSLA", rows, "EODHD", "https://eodhd.com/financial-apis/api-splits-dividends",
                         "来源提供的开高低收 · 未使用分红后复权收盘列",
                         gaps=record.get("calendar_audit", {}).get("missing_sessions"))

    def taiwan(self):
        path = self.root / "twse-finmind-2026-12-10"
        if not (path / "manifest.json").is_file():
            return
        manifest = read(path / "manifest.json")
        with closing(tradfi.read_connection(path / "twse-stock-history.sqlite3")) as db:
            for row in manifest["series"]:
                symbol = row["symbol"]
                rows = db.execute("SELECT day,open,high,low,close,volume FROM bar WHERE symbol=? ORDER BY day",
                                  (symbol,)).fetchall()
                verified = {day for check in row.get("calendar_gaps_official_recheck", [])
                            for day, result in check.get("observed", {}).items() if result["state"] == "no_official_bar"}
                gaps = [day for day in row["calendar_gaps"] if day not in verified]
                self.add(symbol, rows, "FinMind · 台湾证交所抽查", manifest["source_docs"],
                         "原市场成交日线 · 未复权", gaps=gaps)

    def fred(self):
        path = self.root / "fred-2026-12-10"
        if not (path / "manifest.json").is_file():
            return
        ids = {"DCOILWTICO": "CL", "DCOILBRENTEU": "BZ", "DHHNGSP": "NATGAS", "DEXBZUS": "USDBRL"}
        units = {"CL": "USD/桶", "BZ": "USD/桶", "NATGAS": "USD/MMBtu", "USDBRL": "BRL/美元"}
        with closing(tradfi.read_connection(path / "observations.sqlite3")) as db:
            for meta in read(path / "manifest.json")["series"]:
                symbol = ids.get(meta["id"])
                if symbol:
                    rows = [(day, None, None, None, value, None) for day, value in db.execute(
                        "SELECT observation_date,value FROM observation WHERE series=? ORDER BY observation_date",
                        (meta["id"],))]
                    self.add(symbol, rows, "FRED · " + ("美联储" if symbol == "USDBRL" else "美国能源信息署"),
                             meta["source"], "现货参考价 · 单日观察值", kind="reference", gaps=None, unit=units[symbol])

    def incoming(self):
        for file in sorted((self.root / "original-market-imports").glob("*.json")):
            entry = read(file)
            originals = entry.get("originals", [])
            if entry.get("raw"):
                originals = [{"raw": entry["raw"], "sha256": entry["sha256"]}, *originals]
            hashes = {}
            for original in originals:
                name = original["raw"]
                if name != Path(name).name:
                    raise ValueError(f"Invalid archived input name in {file.name}")
                raw = self.root / "original-market-v0167-source" / name
                with raw.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if digest != original["sha256"]:
                    raise ValueError(f"Archived input checksum mismatch: {name}")
                hashes[name] = digest
            self.add(entry["symbol"], entry["rows"], entry["source"], entry["url"], entry["basis"],
                     period=entry.get("period", "1d"), kind=entry.get("kind", "ohlcv"),
                     gaps=entry.get("gaps"), unit=entry.get("unit"), hashes=hashes, price_type=entry.get("priceType"))


class Command(BaseCommand):
    help = "把可核验的原市场行情归档导入本运行环境，数据来源及缺口随序列保存。"

    def add_arguments(self, parser):
        parser.add_argument("--reference-root", type=Path, help="本机原市场数据目录")

    def handle(self, **options):
        target = tradfi.archive_path()
        root = options["reference_root"] or target.parents[2] / "market-reference"
        with TemporaryDirectory(dir=target.parent) as work:
            temporary = Path(work) / target.name
            with closing(sqlite3.connect(temporary)) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                for table in tradfi.TABLES:
                    db.execute(table)
                importer = Importer(root, db)
                importer.dolthub()
                importer.etfs()
                importer.original_samples()
                importer.taiwan()
                importer.fred()
                importer.incoming()
                if not importer.coverage:
                    raise CommandError("没有找到可导入的原市场归档")
                if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise CommandError("归档完整性校验失败")
            os.replace(temporary, target)
        report = {symbol: {period: importer.coverage.get((symbol, period)) for period in tradfi.PERIODS
                           if (symbol, period) in importer.coverage} for symbol in tradfi.INSTRUMENTS}
        target.with_name("tradfi-original-coverage.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        total = sum(value["rows"] for value in importer.coverage.values())
        self.stdout.write(f"{sum(bool(v) for v in report.values())}/{len(report)} 个原市场标的 · {total} 条记录 · {target}")
