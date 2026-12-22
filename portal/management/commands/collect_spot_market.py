"""Operate the public spot order-book and trade recorder."""

import logging
import threading

from django.core.management.base import BaseCommand, CommandError

from portal import finance_spot_collector as collector


class Command(BaseCommand):
    help = "持续归档币安公开现货逐笔成交和顺序校验的增量盘口。"

    def add_arguments(self, parser):
        parser.add_argument("--symbols", nargs="+", default=collector.DEFAULT_SYMBOLS)
        parser.add_argument("--depth-limit", type=int, default=7500)
        parser.add_argument("--trade-history-days", type=int, default=0)
        parser.add_argument("--seconds", type=int, default=0, help="有限时长的采集验收；默认持续运行。")

    def handle(self, **options):
        if options["seconds"] < 0:
            raise CommandError("采集时长必须为非负数")
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        stop = threading.Event()
        timer = threading.Timer(options["seconds"], stop.set) if options["seconds"] else None
        if timer:
            timer.start()
        try:
            collector.run(stop, options["symbols"], options["depth_limit"], options["trade_history_days"])
        except KeyboardInterrupt:
            stop.set()
        except (ValueError, RuntimeError) as exc:
            raise CommandError(str(exc)) from exc
        finally:
            if timer:
                timer.cancel()
