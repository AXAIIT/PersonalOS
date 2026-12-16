import json
import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from . import finance, finance_latest, finance_tradfi as tradfi, finance_tradfi_supplement as supplement
from .management.commands.import_tradfi_history import Importer, dated


class ArchivedHistoryReuseTest(SimpleTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.profile = self.root / "app-data" / "test"
        self.profile.mkdir(parents=True)
        self.project = self.root / "checkout" / "data"
        self.project.mkdir(parents=True)
        self.enterContext(self.settings(DATA_ROOT=self.profile, TRADFI_PROJECT_DATA=self.project,
                                        PROFILE="test", HTTPS_HOST=""))
        self.enterContext(patch.dict(os.environ, {"PERSONALOS_TRADFI_REUSE_FORMAL_ARCHIVE": ""}))
        self.owner = self.enterContext(patch.object(finance, "is_owner", return_value=True))
        self.enterContext(patch.object(finance, "enabled", return_value=True))

    def chart(self, symbol, interval="1d", part="chart", **headers):
        return self.client.get(f"/finance/api/v1/market/tradfi/{symbol}/",
                               {"interval": interval, "part": part}, HTTP_HOST="127.0.0.1", **headers)

    def market(self, **scope):
        return self.client.get("/finance/api/v1/markets/", {"market": "tradfi", **scope}, HTTP_HOST="127.0.0.1")

    def store(self, folder, add_series, *, legacy=False, application_id=0):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / tradfi.ARCHIVE
        with closing(sqlite3.connect(path)) as db, db:
            for sql in tradfi.TABLES:
                db.execute(sql)
            db.execute(f"PRAGMA application_id={application_id}")
            add_series(Importer(folder, db), db)
            if legacy:
                db.execute("UPDATE series SET metadata=json_remove(metadata, '$.coverage.archiveIdentity')")
        return path

    @staticmethod
    def add(importer, code, price="11", *, rows=1, period="1d", day="2025-12-15"):
        # Each test row is synthetic, not a provider download.
        d = date.fromisoformat(day)
        stamps = [str(d - timedelta(days=offset)) for offset in reversed(range(rows))]
        if period != "1d":
            stamps = [dated(d.isoformat()) + 3_600_000 * (offset + 1) for offset in range(rows)]
        suffix = ".HK" if tradfi.INSTRUMENTS[code]["venue"] == "HKEX" else ""
        importer.add(code, [(stamp, "10", "20", "9", price, "8") for stamp in stamps],
                     "旧原市场档案 QA", f"https://finance.yahoo.com/quote/{code}{suffix}/history/",
                     "拆股调整", period=period)

    def test_shared_old_daily_and_intraday_keep_market_detail_and_older_paging(self):
        def all_periods(i, _):
            self.add(i, "AAPL", rows=320)
            self.add(i, "AAPL", rows=4, period="1h")
            self.add(i, "QQQ")
            self.add(i, "0700")
            self.add(i, "2800")
        path = self.store(self.project, all_periods, legacy=True)
        original = path.read_bytes()
        for code in ("AAPL", "QQQ", "0700", "2800"):
            chart = self.chart(code).json()
            self.assertTrue(chart["candles"]["reusedArchive"])
            self.assertEqual(chart["ticker"]["data"]["price"], "11")
        for region, kind, code in (("us", "stock", "AAPL"), ("us", "etf", "QQQ"),
                                   ("hk", "stock", "0700"), ("hk", "etf", "2800")):
            self.assertEqual(self.market(region=region, type=kind).json()["ticker"]["data"][code]["price"], "11")
        chart = self.chart("AAPL").json()["candles"]
        self.assertEqual(len(chart["data"]), 300)
        self.assertTrue(chart["more"])
        page = self.client.get("/finance/api/v1/history/tradfi/AAPL/",
                               {"before": chart["data"][0][0], "series": chart["historySeries"]},
                               HTTP_HOST="127.0.0.1")
        self.assertEqual(len(page.json()["data"]), 20)
        self.assertEqual(len(self.chart("AAPL", "1h").json()["candles"]["data"]), 4)
        self.assertEqual(self.chart("AAPL", "5m").json()["candles"]["state"], "unavailable")
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(tradfi.archive_path().exists())

    def test_original_first_and_old_page_does_not_mix_new_preferred_archive(self):
        self.store(self.project, lambda i, db: self.add(i, "AAPL", rows=310))
        first = self.chart("AAPL").json()["candles"]
        self.store(self.profile, lambda i, db: self.add(i, "AAPL", rows=7, price="17"))
        now = self.chart("AAPL").json()
        self.assertNotIn("reusedArchive", now["candles"])
        self.assertEqual(now["ticker"]["data"]["price"], "17")
        self.assertEqual(len(now["candles"]["data"]), 7)
        stale_page = self.client.get("/finance/api/v1/history/tradfi/AAPL/",
                                     {"before": first["data"][0][0], "series": first["historySeries"]},
                                     HTTP_HOST="127.0.0.1")
        self.assertEqual(stale_page.status_code, 409)
        self.assertNotIn("data", stale_page.json())

    def test_archive_replay_is_private_and_does_not_relabel_a_provider_supplement(self):
        self.store(self.project, lambda i, db: self.add(i, "AAPL"))
        self.assertEqual(self.chart("AAPL").headers["Cache-Control"], "private, no-store")
        for headers in ({"REMOTE_ADDR": "192.0.2.20"}, {"HTTP_FORWARDED": "for=192.0.2.20"},
                        {"HTTP_X_FORWARDED_FOR": "192.0.2.20"}, {"HTTP_SEC_FETCH_SITE": "cross-site"}):
            self.assertEqual(self.chart("AAPL", **headers).json()["candles"]["state"], "unavailable")
        with self.settings(PROFILE="peer-test"):
            self.assertEqual(self.chart("AAPL").json()["candles"]["state"], "unavailable")
        self.owner.return_value = False
        self.assertEqual(self.chart("AAPL").json()["candles"]["state"], "unavailable")
        self.assertNotIn("AAPL", self.market().json()["ticker"]["data"])
        self.owner.return_value = True
        (self.project / tradfi.ARCHIVE).unlink()
        self.store(self.project, lambda i, db: self.add(i, "AAPL"), application_id=supplement.APPLICATION_ID)
        self.assertEqual(self.chart("AAPL").json()["candles"]["state"], "unavailable")

    def test_formal_original_requires_explicit_development_opt_in(self):
        self.store(self.profile.parent / "local", lambda i, db: self.add(i, "AAPL"))
        self.assertEqual(self.chart("AAPL").json()["candles"]["state"], "unavailable")
        with patch.dict(os.environ, {"PERSONALOS_TRADFI_REUSE_FORMAL_ARCHIVE": "1"}):
            self.assertTrue(self.chart("AAPL").json()["candles"]["reusedArchive"])
        self.assertFalse(tradfi.archive_path().exists())

    def test_aaci_recycled_ticker_rejects_older_rows_without_affecting_other_series(self):
        entry = {"name": "Armada Acquisition Corp. III - Class A Ordinary Shares", "venue": "NASDAQ",
                 "group": "美股", "currency": "USD", "timezone": "America/New_York"}
        with patch.dict(tradfi.INSTRUMENTS, {"AACI": entry}):
            def old(i, db):
                self.add(i, "AAPL")
                self.add(i, "AACI", day="2026-03-27")
                raw = db.execute("SELECT metadata FROM series WHERE symbol='AACI'").fetchone()[0]
                metadata = json.loads(raw)
                metadata["coverage"]["first"] = dated("2025-06-05")
                db.execute("UPDATE series SET metadata=? WHERE symbol='AACI'", (json.dumps(metadata),))
                db.execute("INSERT INTO bars VALUES (?,?,?,?,?,?,?,?)",
                           ("AACI", "1d", dated("2025-06-05"), "10", "20", "9", "11", "8"))
            path = self.store(self.project, old)
            self.assertIsNone(self.chart("AACI").json()["ticker"]["data"])
            self.assertTrue(self.chart("AAPL").json()["candles"]["reusedArchive"])
            path.unlink()
            self.store(self.project, lambda i, db: self.add(i, "AACI", day="2026-03-27"))
            self.assertEqual(len(self.chart("AACI").json()["candles"]["data"]), 1)
        self.assertIsNone(tradfi.transition_floor("AACI", entry | {"name": "Armada Acquisition Corp. II Shares"}))

    def test_exact_legacy_roster_only_archive_survives_in_its_existing_profile(self):
        entry = {"name": "Synthetic Nasdaq Stock", "venue": "NASDAQ", "group": "美股",
                 "currency": "USD", "timezone": "America/New_York"}
        with patch.dict(tradfi.INSTRUMENTS, {"POSX": entry}):
            self.store(self.project, lambda i, db: self.add(i, "POSX"), legacy=True)
            self.assertIsNone(self.chart("POSX").json()["ticker"]["data"])
            self.store(self.profile, lambda i, db: self.add(i, "POSX"), legacy=True)
            self.assertEqual(self.chart("POSX").json()["ticker"]["data"]["price"], "11")

    def test_valid_online_quote_is_independent_and_stale_quote_is_rejected(self):
        self.store(self.project, lambda i, db: self.add(i, "AAPL"))
        timestamp = dated("2025-12-16")
        quote = {"state": "ok", "source": "Alpaca", "feed": "iex", "session": "recent",
                 "quotedAt": timestamp + 3_600_000, "ticker": {"time": timestamp, "price": "123"},
                 "rows": [[timestamp, "100", "124", "95", "123", "9"]]}
        with patch.object(finance_latest, "provider_snapshot", return_value=quote):
            response = self.chart("AAPL", part="latest").json()
            self.assertEqual((response["chart"], response["ticker"]["price"]), ("archive", "123"))
            self.assertNotIn("rows", response)
            self.assertNotIn("data", response)
            quote["ticker"]["time"] = dated("2025-12-14")
            self.assertEqual(self.chart("AAPL", part="latest").json()["state"], "outdated")
