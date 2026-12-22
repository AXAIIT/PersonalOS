"""Read-only spot archive coverage audit."""

import json
import sqlite3
from contextlib import closing

from django.conf import settings
from django.core.management.base import BaseCommand

from portal import finance_spot_candles as candles, finance_spot_market as market


class Command(BaseCommand):
    help = "查看现货档案的实际 K 线覆盖、原始成交和盘口连续采集区间。"

    def add_arguments(self, parser):
        parser.add_argument("--symbols", nargs="+", default=[])

    def handle(self, **options):
        symbols = {symbol.upper() for symbol in options["symbols"]}
        result = {"profile": settings.PROFILE, "candles": [], "candleSourceAbsences": [], "candleTimingAnomalies": [],
                  "trades": [], "tradeDays": [], "book": [], "tradeGaps": []}

        def filtered(rows):
            return [dict(row) for row in rows if not symbols or row["symbol"] in symbols]

        try:
            with closing(candles.connection(readonly=True)) as db:
                db.row_factory = sqlite3.Row
                result["candles"] = filtered(db.execute("""SELECT symbol,period,count(*) AS days,sum(count) AS rows,
                    min(first_open) AS first_ms,max(last_open) AS last_ms FROM candle_days GROUP BY symbol,period"""))
                result["candleSourceAbsences"] = filtered(db.execute("""SELECT symbol,period,count(*) AS days FROM candle_absence
                    GROUP BY symbol,period"""))
                result["candleTimingAnomalies"] = filtered(db.execute("""SELECT symbol,period,sum(timing_anomalies) AS rows
                    FROM candle_quality GROUP BY symbol,period HAVING sum(timing_anomalies)>0"""))
        except sqlite3.Error:
            pass
        try:
            with closing(market.connection(readonly=True)) as db:
                db.row_factory = sqlite3.Row
                result["trades"] = filtered(db.execute("""SELECT symbol,count(*) AS trades,min(traded_us) AS first_us,
                    max(traded_us) AS last_us, sum(source='archive') AS archived FROM trades GROUP BY symbol"""))
                result["tradeDays"] = filtered(db.execute("SELECT symbol,day,count,first_id,last_id,gaps,checked_us FROM trade_days"))
                result["book"] = filtered(db.execute("""SELECT s.symbol,s.id,s.snapshot_us,s.initial_id,s.last_id,
                    s.last_event_us,s.ended_us,s.end_reason,count(u.final_id) AS updates FROM book_segments s
                    LEFT JOIN book_updates u ON u.segment_id=s.id GROUP BY s.id ORDER BY s.id DESC"""))
                result["tradeGaps"] = filtered(db.execute("SELECT * FROM trade_gaps WHERE resolved_us IS NULL"))
        except sqlite3.Error:
            pass
        for filename in (candles.ARCHIVE, market.ARCHIVE):
            path = settings.DATA_ROOT / filename
            result[filename] = sum(p.stat().st_size for p in (path, path.with_name(path.name + "-wal")) if p.exists())
        self.stdout.write(json.dumps(result, ensure_ascii=False))
