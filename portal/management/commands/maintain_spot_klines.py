"""Maintain complete daily history and a rolling UTC 30-day minute archive."""

import json
from datetime import UTC, date, datetime, timedelta
from time import sleep

from django.conf import settings
from django.core.management import BaseCommand, CommandError, call_command

from portal import finance_spot_candles as archive
from portal.finance_archive_lock import exclusive


STATE_VERSION = 2


def default_state(retention_days):
    return {
        "schemaVersion": STATE_VERSION,
        "minuteRetentionDays": retention_days,
        "daily": {"through": None, "pendingEnd": None},
        "minute": {"through": None, "pendingStart": None, "pendingEnd": None},
    }


class Command(BaseCommand):
    help = "归档全部现货交易对的完整历史日线，并滚动保留最近指定天数的 1 分钟线。"

    def add_arguments(self, parser):
        parser.add_argument("--minute-retention-days", type=int, default=30)
        parser.add_argument("--workers", type=int, default=2)

    def handle(self, **options):
        retention, workers = options["minute_retention_days"], options["workers"]
        if not 1 <= retention <= 3650 or not 1 <= workers <= 8:
            raise CommandError("分钟线保留天数须为 1 至 3650，并行数须为 1 至 8。")
        state_path = settings.DATA_ROOT / "binance-spot-kline-maintenance-state.json"
        daily_full_report = settings.DATA_ROOT / "binance-spot-daily-klines-audit.json"
        daily_incremental_report = settings.DATA_ROOT / "binance-spot-daily-klines-incremental-audit.json"
        minute_bootstrap_report = settings.DATA_ROOT / "binance-spot-minute-klines-audit.json"
        minute_incremental_report = settings.DATA_ROOT / "binance-spot-minute-klines-incremental-audit.json"
        state = default_state(retention)
        if state_path.exists():
            try:
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                if saved.get("schemaVersion") == STATE_VERSION:
                    state.update({key: saved[key] for key in ("daily", "minute") if isinstance(saved.get(key), dict)})
                    if saved.get("minuteRetentionDays") == retention:
                        state["minute"].setdefault("through", None)
                        state["minute"].setdefault("pendingStart", None)
                        state["minute"].setdefault("pendingEnd", None)
                    else:
                        state["minute"] = default_state(retention)["minute"]
                    state["daily"].setdefault("through", None)
                    state["daily"].setdefault("pendingEnd", None)
            except (OSError, TypeError, ValueError):
                pass

        def persist(status):
            state["status"] = status
            state["updated"] = datetime.now(UTC).isoformat(timespec="seconds")
            stage = state_path.with_suffix(".tmp")
            stage.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            stage.replace(state_path)

        with exclusive("binance-spot-kline-maintenance.lock"):
            while True:
                today = datetime.now(UTC).date()
                try:
                    self.update_minutes(today, retention, workers, state, persist,
                                        minute_bootstrap_report, minute_incremental_report)
                    self.update_daily(today, workers, state, persist,
                                      daily_full_report, daily_incremental_report)
                    persist("current")
                    sleep(3600)
                except (CommandError, OSError, RuntimeError, ValueError) as exc:
                    persist("retry")
                    self.stderr.write(str(exc))
                    self.stderr.flush()
                    sleep(900)

    def update_minutes(self, today, retention, workers, state, persist, bootstrap_report, incremental_report):
        minute = state["minute"]
        rolling_start = today - timedelta(days=retention)
        if minute.get("pendingEnd"):
            start = date.fromisoformat(minute["pendingStart"])
            end = date.fromisoformat(minute["pendingEnd"])
        else:
            through = date.fromisoformat(minute["through"]) if minute.get("through") else None
            if through is None:
                start, end, report = rolling_start, today, bootstrap_report
            elif through < today:
                start, end, report = max(through, rolling_start), today, incremental_report
            else:
                archive.prune_before("1m", rolling_start)
                return
            minute["pendingStart"], minute["pendingEnd"] = start.isoformat(), end.isoformat()
            persist("minute_bootstrap" if through is None else "minute_incremental")
        report = bootstrap_report if minute.get("through") is None else incremental_report
        call_command("backfill_spot_klines", all=True, period="1m", start=start, end=end,
                     workers=workers, resume=True, report=report)
        minute.update(through=end.isoformat(), pendingStart=None, pendingEnd=None)
        persist("minute_saved")
        archive.prune_before("1m", today - timedelta(days=retention))

    def update_daily(self, today, workers, state, persist, full_report, incremental_report):
        daily = state["daily"]
        if daily.get("pendingEnd"):
            start = date.fromisoformat(daily["through"]) if daily.get("through") else None
            end = date.fromisoformat(daily["pendingEnd"])
        else:
            through = date.fromisoformat(daily["through"]) if daily.get("through") else None
            if through is not None and through >= today:
                return
            start, end = through, today
            daily["pendingEnd"] = end.isoformat()
            persist("daily_bootstrap" if through is None else "daily_incremental")
        report = full_report if start is None else incremental_report
        call_command("backfill_spot_klines", all=True, period="1d", start=start, end=end,
                     workers=workers, resume=True, report=report)
        daily.update(through=end.isoformat(), pendingEnd=None)
        persist("daily_saved")
