"""Prune expired spot Kline partitions without touching retained daily history."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from portal import finance_spot_candles as archive
from portal.finance_archive_lock import exclusive


class Command(BaseCommand):
    help = "按 UTC 日期清理过期现货 K 线；可安全压缩 SQLite 文件。"

    def add_arguments(self, parser):
        parser.add_argument("--period", choices=("1m",), default="1m")
        parser.add_argument("--keep-days", type=int, default=30)
        parser.add_argument("--compact", action="store_true")

    def handle(self, **options):
        keep_days = options["keep_days"]
        if not 1 <= keep_days <= 3650:
            raise CommandError("保留天数必须在 1 至 3650 之间。")
        cutoff = datetime.now(UTC).date() - timedelta(days=keep_days)
        path = settings.DATA_ROOT / archive.ARCHIVE
        before = {"main_bytes": path.stat().st_size if path.exists() else 0,
                  "wal_bytes": path.with_name(path.name + "-wal").stat().st_size
                  if path.with_name(path.name + "-wal").exists() else 0}
        try:
            with exclusive("binance-spot-kline-maintenance.lock"), \
                    exclusive("binance-spot-kline-backfill.lock"):
                result = archive.prune_before(options["period"], cutoff)
                if options["compact"]:
                    with closing(archive.connection()) as db:
                        checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                        if checkpoint and checkpoint[0]:
                            raise CommandError("WAL 有活动读取者，已完成分区删除，但未执行数据库压缩。")
                        db.execute("VACUUM")
                        checkpoint = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                        if checkpoint and checkpoint[0]:
                            raise CommandError("压缩已完成，但 WAL 尚未截断。")
        except RuntimeError as exc:
            raise CommandError(str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise CommandError(f"K 线数据库清理或压缩失败：{exc}") from exc
        after = {"main_bytes": path.stat().st_size if path.exists() else 0,
                 "wal_bytes": path.with_name(path.name + "-wal").stat().st_size
                 if path.with_name(path.name + "-wal").exists() else 0}
        result.update(keepDays=keep_days, before=before, after=after, compacted=options["compact"])
        self.stdout.write(str(result))
