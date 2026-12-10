"""Fill the per-profile Binance history cache for currently listed markets."""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from portal import finance
from portal.finance_history import DAY, archived_daily, candle_rows, daily_boundary, save_daily_archive, save_daily_catalog


PAGE_SIZE = 1000


class BinanceDaily:
    def __init__(self):
        self.lock = Lock()
        self.next_call = 0

    def wait_for_slot(self):
        while True:
            with self.lock:
                delay = self.next_call - monotonic()
                if delay <= 0:
                    self.next_call = monotonic() + 1 / 7
                    return
            sleep(delay)

    def page(self, market, symbol, start, before):
        url = finance.upstream_url("klines", {"symbol": symbol, "interval": "1d", "startTime": start,
                                             "endTime": before - 1, "limit": PAGE_SIZE}, market)
        issue = None
        for attempt in range(4):
            self.wait_for_slot()
            try:
                response = finance.upstream_get(url, timeout=(5, 10), allow_redirects=False)
                if response.status_code == 200:
                    rows = candle_rows(response.json(), start, before)
                    if any(row[0] % DAY for row in rows):
                        raise ValueError("Unaligned UTC daily candle")
                    return rows
                issue = f"HTTP {response.status_code}"
                if response.status_code in (418, 429):
                    with self.lock:
                        self.next_call = max(self.next_call, monotonic() + finance.delay_from(response))
                elif response.status_code < 500:
                    break
            except (requests.RequestException, ArithmeticError, ValueError, TypeError, IndexError) as exc:
                issue = type(exc).__name__
            if attempt < 3:
                sleep(2 ** attempt / 2)
        raise RuntimeError(issue)

    def collect(self, market, symbol, before, refresh):
        cached = None if refresh else archived_daily(market, symbol)
        floor = finance.history_start(market, symbol)
        if cached and cached["end"] >= before and cached["data"][0][0] >= floor and cached["data"][-1][0] >= before - DAY:
            return {"market": market, "symbol": symbol, "state": "saved", "reused": True}
        rows = [row for row in cached["data"] if row[0] >= floor] if cached else []
        cursor = max(floor, rows[-1][0] + DAY) if rows else floor
        while cursor < before:
            batch = self.page(market, symbol, cursor, before)
            rows.extend(batch)
            if len(batch) < PAGE_SIZE:
                break
            cursor = batch[-1][0] + DAY
        if not rows:
            return {"market": market, "symbol": symbol, "state": "no_source_rows"}
        save_daily_archive(market, symbol, before, rows, finance.timestamp())
        return {"market": market, "symbol": symbol, "state": "saved", "reused": False}


class Command(BaseCommand):
    help = "下载当前币安现货和 TradFi 的全部可查询日线，复用已校验的本地历史。"

    def add_arguments(self, parser):
        parser.add_argument("--market", choices=["all", *finance.MARKETS], default="all")
        parser.add_argument("--symbols", nargs="+", help="只处理这些代码，省略则按币安目录处理全部。")
        parser.add_argument("--workers", type=int, default=10)
        parser.add_argument("--refresh", action="store_true", help="从币安起点重查已保存品种。")
        parser.add_argument("--report", type=Path, default=settings.DATA_ROOT / "binance-daily-audit.json")

    def handle(self, **options):
        workers = options["workers"]
        if not 1 <= workers <= 16:
            raise CommandError("--workers 必须在 1 到 16 之间")
        markets = tuple(finance.MARKETS) if options["market"] == "all" else (options["market"],)
        requested = {s.upper() for s in options["symbols"] or ()}
        targets = {}
        for market in markets:
            catalog = finance.catalog(market)
            if catalog["state"] != "ok" or not catalog["data"]:
                raise CommandError(f"币安 {market} 目录不可用 ({catalog['state']})")
            save_daily_catalog(market, catalog)
            targets[market] = sorted(s for s in catalog["data"] if not requested or s in requested)
        unknown = requested.difference(*(set(t) for t in targets.values()))
        if unknown:
            raise CommandError(f"目录未找到代码 {', '.join(sorted(unknown))}")
        now = int(datetime.now(UTC).timestamp() * 1000)
        before = now // DAY * DAY
        course = BinanceDaily()
        report = options["report"]
        results = []
        self.stdout.write(f"数据目录 {settings.DATA_ROOT} · 共 {sum(map(len, targets.values()))} 个品种")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            scheduled = {pool.submit(course.collect, market, symbol, before, options["refresh"]): (market, symbol)
                         for market, symbols in targets.items() for symbol in symbols}
            for future in as_completed(scheduled):
                market, symbol = scheduled[future]
                try:
                    result = future.result()
                    if result["state"] == "saved":
                        first, last, ends, count, gaps, checked = daily_boundary(market, symbol)
                        result.update(first_open=first, last_open=last, ends=ends, candles=count,
                                      gaps=json.loads(gaps), checked=checked)
                except Exception as exc:
                    result = {"market": market, "symbol": symbol, "state": "error", "error": str(exc)}
                results.append(result)
                if len(results) % 25 == 0 or len(results) == len(scheduled):
                    self.write_report(report, targets, before, results)
                    self.stdout.write(f"{len(results)}/{len(scheduled)} · 已存 {sum(r['state'] == 'saved' for r in results)}")
        failed = [r for r in results if r["state"] != "saved"]
        if failed:
            raise CommandError(f"{len(failed)} 个品种未写入日线。详见 {report}")

    @staticmethod
    def write_report(path, targets, before, results):
        payload = {"source": "Binance public REST", "profile": settings.PROFILE,
                   "before_utc_ms": before, "targets": targets, "updated_utc": finance.timestamp(),
                   "results": sorted(results, key=lambda r: (r["market"], r["symbol"]))}
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_suffix(path.suffix + ".tmp")
        staged.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        staged.replace(path)
