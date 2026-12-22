"""Backfill spot Klines from checked public ZIP files and REST."""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from portal import finance, finance_spot_candles as archive


class Command(BaseCommand):
    help = "按 UTC 日归档币安现货完整 K 线字段，支持校验、续跑和全市场补录。"

    def add_arguments(self, parser):
        selection = parser.add_mutually_exclusive_group(required=True)
        selection.add_argument("--all", action="store_true", help="当前币安现货目录中的全部交易对。")
        selection.add_argument("--symbols", nargs="+", help="显式交易对代码。")
        parser.add_argument("--period", choices=archive.PERIODS, default="1m")
        parser.add_argument("--start", type=date.fromisoformat, help="起始 UTC 日期；省略时从交易对的首根 K 线开始。")
        parser.add_argument("--end", type=date.fromisoformat, help="结束 UTC 日期（不含）；默认今天。")
        parser.add_argument("--workers", type=int, default=2)
        parser.add_argument("--refresh", action="store_true")
        parser.add_argument("--report", type=Path, default=settings.DATA_ROOT / "binance-spot-klines-audit.json")

    def handle(self, **options):
        workers, period = options["workers"], options["period"]
        today = datetime.now(UTC).date()
        end = options["end"] or today
        if not 1 <= workers <= 8 or end > today or (options["start"] and options["start"] >= end):
            raise CommandError("日期范围只能包含已结束 UTC 日；并行数为 1 至 8。")
        catalog = finance.catalog("spot")
        if catalog["state"] != "ok" or not catalog["data"]:
            raise CommandError("币安现货目录暂不可用。")
        requested = {symbol.upper() for symbol in options["symbols"] or ()}
        if requested - catalog["data"].keys():
            raise CommandError("目录中没有 " + ", ".join(sorted(requested - catalog["data"].keys())))
        targets = sorted(requested or catalog["data"], key=lambda code: (code not in finance.FAVORITES, code))
        results = []
        report = options["report"]

        def collect(symbol):
            floor = finance.history_start("spot", symbol)
            first = archive.rest_page(symbol, period, floor, archive.stamp(end), limit=1)
            if not first:
                return {"symbol": symbol, "period": period, "state": "no_source_rows"}
            listed = datetime.fromtimestamp(first[0][0] / 1000, UTC).date()
            start = max(listed, options["start"] or listed)
            if start >= end:
                return {"symbol": symbol, "period": period, "state": "outside_range"}
            result = archive.archive_range(symbol, period, start, end, refresh=options["refresh"])
            return {**result, "start": start.isoformat(), "end": end.isoformat(),
                    "state": "partial" if result["missing"] else "saved"}

        def write_report():
            report.parent.mkdir(parents=True, exist_ok=True)
            staged = report.with_suffix(report.suffix + ".tmp")
            data = {"profile": settings.PROFILE, "period": period, "end": end.isoformat(),
                    "targets": targets, "updated_utc": finance.timestamp(), "results": results}
            staged.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            staged.replace(report)

        self.stdout.write(f"{settings.DATA_ROOT} · {period} · {len(targets)} 个交易对 · {workers} 并行")
        self.stdout.flush()
        write_report()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            scheduled = {pool.submit(collect, symbol): symbol for symbol in targets}
            for future in as_completed(scheduled):
                symbol = scheduled[future]
                try:
                    result = future.result()
                except Exception as exc:
                    result = {"symbol": symbol, "period": period, "state": "error", "error": str(exc)}
                results.append(result)
                write_report()
                self.stdout.write(f"{len(results)}/{len(targets)} {symbol} {result['state']} · {result.get('saved', 0)} 天新增")
                self.stdout.flush()
        failed = sum(result["state"] not in {"saved", "outside_range"} for result in results)
        if failed:
            raise CommandError(f"{failed} 个交易对仍有缺口或错误。详见 {report}")
