"""Resume a full spot-minute bootstrap, then extend it through each closed UTC day."""

import json
from datetime import UTC, date, datetime
from time import sleep

from django.conf import settings
from django.core.management import BaseCommand, CommandError, call_command

from portal.finance_archive_lock import exclusive


class Command(BaseCommand):
    help = "从全部现货交易对上市起持续归档 1 分钟 K 线，并补录以后每个闭合 UTC 日。"

    def add_arguments(self, parser):
        parser.add_argument("--initial-end", type=date.fromisoformat, required=True)
        parser.add_argument("--workers", type=int, default=2)

    def handle(self, **options):
        initial, workers = options["initial_end"], options["workers"]
        if initial > datetime.now(UTC).date() or not 1 <= workers <= 8:
            raise CommandError("无效初始截止日期或并行数")
        state_path = settings.DATA_ROOT / "binance-spot-minute-maintenance-state.json"
        full_report = settings.DATA_ROOT / "binance-spot-klines-audit.json"
        daily_report = settings.DATA_ROOT / "binance-spot-klines-incremental-audit.json"
        state = {"initialEnd": initial.isoformat(), "through": None, "fullChecked": None, "pendingEnd": None}
        if state_path.exists():
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            if saved.get("initialEnd") != state["initialEnd"]:
                raise CommandError("已有归档维护状态与初始截止日期不一致")
            state.update(saved)

        def persist(status):
            state["status"] = status
            state["updated"] = datetime.now(UTC).isoformat(timespec="seconds")
            stage = state_path.with_suffix(".tmp")
            stage.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            stage.replace(state_path)

        with exclusive("binance-spot-minute-maintenance.lock"):
            while True:
                today = datetime.now(UTC).date()
                try:
                    if state["fullChecked"] != today.isoformat():
                        persist("bootstrap")
                        call_command("backfill_spot_klines", all=True, period="1m", end=initial,
                                     workers=workers, resume=True, report=full_report)
                        state["fullChecked"] = today.isoformat()
                        if not state["through"]:
                            state["through"] = initial.isoformat()
                        persist("bootstrap_saved")
                    through = date.fromisoformat(state["through"])
                    today = datetime.now(UTC).date()
                    if today > through:
                        end = date.fromisoformat(state["pendingEnd"]) if state["pendingEnd"] else today
                        state["pendingEnd"] = end.isoformat()
                        persist("incremental")
                        call_command("backfill_spot_klines", all=True, period="1m", start=through, end=end,
                                     workers=workers, resume=True, report=daily_report)
                        state.update(through=end.isoformat(), pendingEnd=None)
                    persist("current")
                    sleep(3600)
                except (CommandError, OSError, ValueError) as exc:
                    persist("retry")
                    self.stderr.write(str(exc))
                    self.stderr.flush()
                    sleep(900)
