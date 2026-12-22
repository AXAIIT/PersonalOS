"""Import the official checked Binance raw trade archives for selected days."""

from datetime import UTC, date, datetime, timedelta
import shutil

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from portal import finance, finance_spot_market as archive


class Command(BaseCommand):
    help = "下载指定现货交易对的逐笔成交日档（官方 SHA-256 校验，按成交 ID 去重）。"

    def add_arguments(self, parser):
        parser.add_argument("--symbols", nargs="+", default=finance.FAVORITES)
        parser.add_argument("--start", type=date.fromisoformat, required=True)
        parser.add_argument("--end", type=date.fromisoformat, help="结束 UTC 日期（不含），默认今天。")

    def handle(self, **options):
        today = datetime.now(UTC).date()
        start, end = options["start"], options["end"] or today
        if not start < end <= today:
            raise CommandError("只能归档已闭合 UTC 日期")
        symbols = sorted(set(symbol.upper() for symbol in options["symbols"]))
        catalog = finance.catalog("spot")
        if catalog["state"] != "ok" or not catalog["data"] or set(symbols) - catalog["data"].keys():
            raise CommandError("币安现货目录不可用或交易对无效")
        failures = 0
        for symbol in symbols:
            for offset in range((end - start).days):
                if shutil.disk_usage(settings.DATA_ROOT).free < 20 * 1024**3:
                    raise CommandError("剩余磁盘不足 20 GiB，停止下载；已保存数据可复用")
                day = start + timedelta(days=offset)
                try:
                    result = archive.archive_trade_day(symbol, day)
                    self.stdout.write(f"{symbol} {day} {result['state']} · {result['count']} 笔")
                    failures += result["state"] not in {"saved", "reused"}
                except Exception as exc:
                    failures += 1
                    self.stderr.write(f"{symbol} {day} error · {exc}")
                self.stdout.flush()
        if failures:
            raise CommandError(f"{failures} 个交易对日期尚未归档")
