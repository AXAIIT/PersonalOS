import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from . import finance, finance_alpaca, finance_latest, finance_tradfi as tradfi
from . import finance_tradfi_supplement as supplement
from .management.commands import backfill_tradfi_history as command
from .management.commands.import_tradfi_history import Importer, dated


class TradfiSupplementTests(SimpleTestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(DATA_ROOT=Path(tmp), PROFILE="test", HTTPS_HOST=""))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.owner = self.enterContext(patch.object(finance, "is_owner", return_value=True))
        us = {"name": "Synthetic US", "venue": "NASDAQ", "currency": "USD", "timezone": "America/New_York",
              "group": "美股", "listed": "2023-01-01"}
        hk = {"name": "Synthetic HK", "venue": "HKEX", "currency": "HKD", "timezone": "Asia/Hong_Kong",
              "group": "ETF", "listed": "2023-01-01", "exchangeCode": "08881"}
        self.catalog = {"POSX": us, "POSY": {**us, "group": "ETF"}, "POSZ": {**us, "listed": ""},
                        "8881": hk, "8882": {**hk, "exchangeCode": "08882", "group": "香港证券"},
                        "XNAS.BZ": {**us, "displaySymbol": "BZ", "catalogOnly": True}}
        self.enterContext(patch.object(tradfi, "visible_catalog", return_value=self.catalog))
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", {**tradfi.INSTRUMENTS, **self.catalog}))
        self.enterContext(patch.object(tradfi, "HK_ROSTER", {key: self.catalog[key] for key in ("8881", "8882")}))
        self.env = {"APCA_API_KEY_ID": "dummy-only", "APCA_API_SECRET_KEY": "dummy-secret", "TWELVE_DATA_API_KEY": "dummy-hk"}
        self.enterContext(patch.dict(os.environ, self.env))
        self.enterContext(patch.object(finance_alpaca, "_now", return_value=datetime(2025, 12, 16, 16, tzinfo=UTC)))
        self.enterContext(patch.object(finance_latest, "_hong_kong_date", return_value=date(2025, 12, 16)))
        self.enterContext(patch.object(finance_alpaca, "_retry_at", 0))
        self.enterContext(patch.object(finance_latest, "_retry_at", 0))
        self.now = datetime(2025, 12, 16, 16, tzinfo=UTC).timestamp()
        self.enterContext(patch.object(command, "time", side_effect=lambda: self.now))
        self.enterContext(patch.object(supplement, "time", side_effect=lambda: self.now))
        self.request = self.enterContext(patch.object(finance_latest.requests, "get", side_effect=self.responses))

    @staticmethod
    def response(data=None, code=200, headers=None):
        return Mock(status_code=code, headers=headers or {}, json=Mock(return_value=data))

    def responses(self, url, **args):
        params = args["params"]
        days = [date(2025, 12, 15) - timedelta(days=i) for i in reversed(range(490))]
        days = [d for d in days if d.weekday() < 5]
        if url.endswith("/bars"):
            name = url.split("/")[-2]
            self.assertEqual(params["feed"], "sip")
            self.assertNotEqual(params["asof"], "-")
            earliest = datetime.fromisoformat(params["start"]).date()
            from zoneinfo import ZoneInfo
            bars = [{"t": datetime.combine(day, datetime.min.time(), ZoneInfo("America/New_York")).isoformat(),
                     "o": "10", "h": "12", "l": "9", "c": "11", "v": 128} for day in days if day >= earliest]
            return self.response({"symbol": name, "bars": bars})
        self.assertTrue(url.endswith("/time_series"))
        self.assertEqual(params["mic_code"], "XHKG")
        self.assertEqual(params["end_date"], "2025-12-15")
        if params.get("start_date"):
            days = [day for day in days if day >= date.fromisoformat(params["start_date"])]
        bars = [{"datetime": str(d), "open": "20", "high": "24", "low": "19", "close": "21", "volume": "128"}
                for d in reversed(days[-params["outputsize"]:])]
        return self.response({"meta": {"symbol": params["symbol"], "mic_code": "XHKG", "currency": "HKD", "type": "ETF",
                                      "interval": "1day"}, "values": bars})

    def run_command(self, *args, apply=False):
        stream = StringIO()
        apply_flags = ("--apply", "--confirm-local-storage", "--retain-days", "7") if apply else ()
        call_command("backfill_tradfi_history", *(*args, *apply_flags), stdout=stream)
        output = stream.getvalue()
        self.assertNotIn("dummy-", output)
        return output

    def get(self, symbol, *, part="chart", **kwargs):
        return self.client.get(f"/finance/api/v1/market/tradfi/{symbol}/", {"part": part, **kwargs}, HTTP_HOST="127.0.0.1")

    def primary(self, symbol):
        with closing(sqlite3.connect(tradfi.archive_path())) as db, db:
            for sql in tradfi.TABLES:
                db.execute(sql)
            Importer(Path("."), db).add(symbol, [("2025-11-01", 40, 43, 37, 42, 5)],
                "Nasdaq", f"https://www.nasdaq.com/market-activity/stocks/{symbol.lower()}/historical", "fixture")

    def test_scoped_dry_run_and_storage_confirmation_leave_disk_and_network_alone(self):
        dry = self.run_command("--region", "us", "--type", "stock", "--symbols", "POSX", "POSZ", "XNAS.BZ")
        self.assertIn("POSX · Alpaca · SIP", dry)
        self.assertIn("POSZ · 尚无现行证券身份起始日", dry)
        self.assertIn("XNAS.BZ · 缺少安全身份或来源", dry)
        self.assertNotIn("8881", dry)
        with self.assertRaises(CommandError):
            call_command("backfill_tradfi_history", "--apply")
        with self.settings(HTTPS_HOST="example.test"):
            with self.assertRaises(CommandError):
                self.run_command()
        self.assertFalse(supplement.path().exists())
        self.request.assert_not_called()

    def test_exchange_verified_identity_cutoffs_cannot_be_overridden_to_earlier_dates(self):
        us = self.catalog["POSX"] | {"listed": ""}
        for symbol, issuer, venue, cutoff in (
            ("AVRX", "Avere Therapeutics, Inc. Common Stock", "NASDAQ", "2026-12-14"),
            ("TBIT", "21Shares Bitcoin ETF Shares", "Cboe BZX", "2026-12-15"),
            ("DXR", "Daxor Corporation Common Stock", "NASDAQ", "2026-12-01"),
            ("BIP", "Brookfield Infrastructure Partners Inc. Class A Subordinate Voting Shares", "NYSE", "2026-11-23"),
        ):
            entry = us | {"name": issuer, "venue": venue, "group": "ETF" if symbol == "TBIT" else "美股"}
            manual = {"name": issuer, "venue": venue, "since": "2020-01-01", "url": "https://www.sec.gov/a"}
            self.assertEqual(supplement.verified_floor(symbol, entry, manual)["since"], cutoff)
            self.assertIsNone(supplement.verified_floor(symbol, entry | {"name": "Different company"}))

    def test_us_saved_prior_bars_page_only_for_local_owner_and_never_overlap_primary(self):
        text = self.run_command("--region", "us", "--type", "stock", "--limit", "1", "--bars", "350", apply=True)
        self.assertIn("POSX · Alpaca · SIP · 350 根", text)
        chart = self.get("POSX").json()
        self.assertTrue(chart["candles"]["supplement"])
        self.assertTrue(chart["candles"]["more"])
        self.assertEqual(len(chart["candles"]["data"]), 300)
        self.assertEqual(chart["ticker"]["data"]["price"], "11")
        self.assertNotEqual(self.get("POSX", interval="1w").json()["candles"]["data"], [])
        self.assertEqual(self.get("POSX", interval="1m").json()["candles"]["state"], "unavailable")
        history = "/finance/api/v1/history/tradfi/POSX/"
        cursor = chart["candles"]["data"][0][0]
        self.assertEqual(len(self.client.get(history, {"before": cursor}, HTTP_HOST="127.0.0.1").json()["data"]), 50)
        self.assertEqual(self.get("POSX", part="latest").json(), {"historyOnly": True, "state": "archive"})
        listing = "/finance/api/v1/markets/?market=tradfi&region=us&type=stock"
        market = self.client.get(listing, HTTP_HOST="127.0.0.1")
        self.assertEqual(market.json()["ticker"]["data"]["POSX"]["price"], "11")
        self.assertEqual(market["Cache-Control"], "private, no-store")
        self.owner.return_value = False
        self.assertEqual(self.get("POSX").json()["candles"]["state"], "unavailable")
        self.assertEqual(self.client.get(history, {"before": cursor}, HTTP_HOST="127.0.0.1").status_code, 404)
        self.assertNotIn("POSX", self.client.get(listing, HTTP_HOST="127.0.0.1").json()["ticker"]["data"])
        self.assertEqual(self.get("AAPL", part="latest").json()["state"], "unconfigured")
        self.owner.return_value = True
        self.primary("POSX")
        original = tradfi.archive_path().read_bytes()
        self.assertIn("已有原归档：1", self.run_command("--symbols", "POSX", apply=True))
        now = self.get("POSX").json()
        self.assertNotIn("supplement", now["candles"])
        self.assertEqual(now["ticker"]["data"]["price"], "42")
        self.assertEqual(tradfi.archive_path().read_bytes(), original)
        self.request.assert_called_once()

    def test_one_source_missing_key_does_not_block_other_and_rerun_progresses(self):
        with patch.dict(os.environ, {"TWELVE_DATA_API_KEY": ""}):
            output = self.run_command("--limit", "1", "--bars", "15", apply=True)
            self.assertIn("未配置 Twelve Data · HKEX：1", output)
            self.assertIn("已补标的：1", output)
            self.assertIn("POSX · Alpaca · SIP · 15 根", output)
        self.assertIn("8881 · Twelve Data · HKEX · 15 根", self.run_command("--limit", "1", "--bars", "15", apply=True))
        self.assertEqual(self.get("8881").json()["candles"]["source"], "Twelve Data · HKEX")
        with self.settings(PROFILE="peer-test"):
            self.assertEqual(self.get("8881").json()["candles"]["state"], "unavailable")
        self.assertEqual(self.request.call_count, 2)

    def test_invalid_provider_row_and_persistent_limit_no_retry_on_immediate_rerun(self):
        self.request.side_effect = None
        self.request.return_value = self.response(code=429, headers={"Retry-After": "120"})
        self.assertIn("来源限流", self.run_command("--region", "us", apply=True))
        self.assertIn("等待来源配额或权限：2", self.run_command("--region", "us", apply=True))
        self.request.assert_called_once()
        self.request.return_value = self.response({"meta": {"symbol": "8881", "mic_code": "XHKG", "currency": "USD", "type": "ETF", "interval": "1day"}, "values": []})
        self.assertIn("无可用或可核验的数据", self.run_command("--region", "hk", apply=True))
        self.assertFalse(supplement.series_rows())

    def test_reviewed_floor_is_exact_and_expired_or_edited_metadata_is_not_served(self):
        manifest = supplement.path().with_name("fixture-floors.json")
        manifest.write_text(json.dumps({"POSZ": {"name": "Synthetic US", "venue": "NASDAQ", "since": "2025-12-12",
                                                "url": "https://www.nasdaq.com/example"}}))
        output = self.run_command("--symbols", "POSZ", "--identity-floors", str(manifest), apply=True)
        self.assertIn("POSZ · Alpaca · SIP · 2 根", output)
        self.assertEqual(self.request.call_args.kwargs["params"]["start"][:10], "2025-12-12")
        self.assertEqual(len(self.get("POSZ").json()["candles"]["data"]), 2)
        with closing(sqlite3.connect(supplement.path())) as db, db:
            saved = db.execute("SELECT metadata FROM series WHERE symbol='POSZ'").fetchone()[0]
            altered = json.loads(saved)
            altered["identity"]["venue"] = "NYSE"
            db.execute("UPDATE series SET metadata=? WHERE symbol='POSZ'", (json.dumps(altered),))
        self.assertEqual(self.get("POSZ").json()["candles"]["state"], "unavailable")
        with closing(sqlite3.connect(supplement.path())) as db, db:
            db.execute("UPDATE series SET metadata=? WHERE symbol='POSZ'", (saved,))
        self.now += 7 * 86400
        self.assertEqual(self.get("POSZ").json()["candles"]["state"], "unavailable")
        self.assertIn("待删除过期补充序列 1 个", self.run_command("--purge-expired"))
        self.assertIn("已删除过期补充序列 1 个", self.run_command("--purge-expired", apply=True))
        with closing(sqlite3.connect(supplement.path())) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM bars").fetchone(), (0,))
