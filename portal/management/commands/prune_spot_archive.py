"""Delete expired spot trade and order-book records and optionally compact SQLite."""

from contextlib import closing
from datetime import UTC, datetime, timedelta

from django.core.management.base import BaseCommand, CommandError

from portal import finance_spot_market as market
from portal.finance_archive_lock import exclusive


class Command(BaseCommand):
    help = "按 UTC 日期保留近期币安现货成交和盘口，并可压缩数据库文件。"

    def add_arguments(self, parser):
        parser.add_argument("--keep-days", type=int, default=7)
        parser.add_argument("--compact", action="store_true")

    def handle(self, **options):
        keep_days = options["keep_days"]
        if not 1 <= keep_days <= 30:
            raise CommandError("保留天数必须在 1 至 30 之间。")
        cutoff = datetime.now(UTC).date() - timedelta(days=keep_days - 1)
        try:
            with exclusive("binance-spot-collector.lock"):
                result = market.prune_before(cutoff)
                if options["compact"]:
                    if result["deferred_active_segments"]:
                        raise CommandError("仍有跨越保留边界的活动盘口段；请等待采集器重开盘口段后再压缩。")
                    with closing(market.connection()) as db:
                        checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                        if checkpoint and checkpoint[0]:
                            raise CommandError("WAL 仍有活动读取者，未执行数据库压缩。")
                        db.execute("VACUUM")
                        checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                        if checkpoint and checkpoint[0]:
                            raise CommandError("压缩完成后 WAL 未能截断。")
        except RuntimeError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"UTC cutoff {cutoff.isoformat()} · {result}")
