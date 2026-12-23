"""Launch the opt-in minute archive maintainer at a lower process priority."""

import json
import logging
import os
import subprocess
import sys

from django.conf import settings

LOG = logging.getLogger(__name__)
CONFIG = "binance-spot-kline-maintenance.json"


def configured_worker(stop):
    config_path = settings.DATA_ROOT / CONFIG
    if not config_path.exists():
        return
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        if config.get("enabled") is not True:
            return
        args = [sys.executable, "manage.py", "maintain_spot_klines",
                "--minute-retention-days", str(config.get("minuteRetentionDays", 30)),
                "--workers", str(config.get("workers", 2)), "--no-color"]
        flags = (subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0
        log_path = settings.DATA_ROOT / "binance-spot-klines-maintenance.log"
        while not stop.is_set():
            with log_path.open("ab") as log:
                process = subprocess.Popen(args, cwd=settings.BASE_DIR, stdout=log, stderr=subprocess.STDOUT,
                                           creationflags=flags)
                while process.poll() is None and not stop.wait(2):
                    pass
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                if not stop.is_set():
                    LOG.warning("Minute archive process exited (%s); retrying in 5 minutes", process.returncode)
            if stop.wait(300):
                return
    except Exception:
        LOG.exception("Unable to start minute archive maintenance")
