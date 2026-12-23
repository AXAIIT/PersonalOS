import io
import threading
import zipfile
from contextlib import closing
from datetime import date, datetime, UTC
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests
from django.test import SimpleTestCase

from . import finance_spot_market as archive, finance_spot_collector as collector


class SpotMarketArchiveTest(SimpleTestCase):
    def setUp(self):
        self.enterContext(self.settings(DATA_ROOT=Path(self.enterContext(TemporaryDirectory()))))
        self.db = self.enterContext(closing(archive.connection()))
        self.symbol = "BTCUSDT"
        self.time = archive.now_us()

    def trade(self, trade_id):
        return {"e": "trade", "s": self.symbol, "t": trade_id, "T": self.time, "p": "100", "q": "1", "m": False}

    def depth(self, first, last, stamp):
        return {"e": "depthUpdate", "s": self.symbol, "U": first, "u": last, "E": stamp,
                "b": [["99", "0"], ["98", "5"]], "a": [["101", "2"]]}

    def test_live_trades_deduplicate_and_record_gap(self):
        capture = collector.Capture(self.db, self.symbol, 1000)
        capture.trade(self.trade(10))
        capture.trade(self.trade(12))
        capture.trade(self.trade(12))
        capture.flush()
        self.assertEqual(self.db.execute("SELECT trade_id FROM trades ORDER BY trade_id").fetchall(), [(10,), (12,)])
        self.assertEqual(self.db.execute("SELECT first_id,last_id,resolved_us FROM trade_gaps").fetchone(), (11, 11, None))
        with self.db:
            self.db.execute(archive.TRADE_IMPORT, archive.trade_row(self.symbol, 11, self.time, "100", "1", False,
                                                                   "100", True, "rest"))
            archive.resolve_trade_gaps(self.db, self.symbol, 11, 11)
        self.assertIsNotNone(self.db.execute("SELECT resolved_us FROM trade_gaps").fetchone()[0])

    def test_book_has_replayable_contiguous_segment_and_rejects_gap(self):
        capture = collector.Capture(self.db, self.symbol, 1000)
        seed = {"lastUpdateId": 100, "bids": [["99", "2"]], "asks": [["101", "1"]]}
        stop = threading.Event()
        stamp = self.time + 2_000_000
        with patch.object(collector, "snapshot", return_value=seed):
            capture.depth(self.depth(99, 100, self.time), stop, self.time)
        capture.depth(self.depth(101, 104, stamp), stop, self.time)
        capture.flush()
        book = archive.replay_book(capture.segment, stamp)
        self.assertEqual(book, {"sequence": 104, "bids": [("98", "5")], "asks": [("101", "2")]})
        with self.assertRaisesRegex(ValueError, "Book update gap"):
            capture.depth(self.depth(106, 108, stamp + 1000), stop, self.time)
        capture.close("sequence gap")
        self.assertEqual(self.db.execute("SELECT last_id,end_reason FROM book_segments").fetchone(), (104, "sequence gap"))
        self.assertIsNone(archive.replay_book(capture.segment, stamp + 1000))

    def test_checked_trade_zip_adds_source_fields_and_resolves_live_gaps(self):
        day = date(2025, 1, 2)
        stamp = int(datetime.combine(day, datetime.min.time(), UTC).timestamp()) * 1_000_000
        content = io.BytesIO()
        filename = "BTCUSDT-trades-2025-01-02.zip"
        with zipfile.ZipFile(content, "w") as zipped:
            zipped.writestr(filename.removesuffix(".zip") + ".csv", f"20,10,1,10,{stamp},False,True\n21,11,2,22,{stamp+1},True,True\n")
        with self.db:
            self.db.execute(archive.TRADE_INSERT, archive.trade_row(self.symbol, 20, stamp, "10", "1", False))
            self.db.execute("INSERT INTO trade_gaps(symbol,first_id,last_id,detected_us) VALUES(?,?,?,?)", (self.symbol, 21, 21, stamp))
        content.seek(0)
        result = archive.import_trade_zip(self.db, self.symbol, stamp, content, filename, "checked-source", "digest")
        self.assertEqual(result["count"], 2)
        self.assertEqual(self.db.execute("SELECT source,quote_quantity FROM trades ORDER BY trade_id").fetchall(),
                         [("archive", "10"), ("archive", "22")])
        self.assertIsNotNone(self.db.execute("SELECT resolved_us FROM trade_gaps").fetchone()[0])
        content.seek(0)
        archive.import_trade_zip(self.db, self.symbol, stamp, content, filename, "checked-source", "digest")
        self.assertEqual(self.db.execute("SELECT count(*) FROM trades").fetchone()[0], 2)

    def test_depth_snapshot_uses_general_public_api_when_data_only_host_has_tls_failure(self):
        snapshot = {"lastUpdateId": 100, "bids": [["99", "2"]], "asks": [["101", "1"]]}
        with patch.object(collector.finance, "upstream_get",
                          side_effect=[requests.exceptions.SSLError("dedicated host unavailable"),
                                       MockResponse(snapshot)]) as request:
            result = collector.snapshot(self.symbol, 1000, threading.Event())
        self.assertEqual(result, snapshot)
        self.assertIn("data-api.binance.vision", request.call_args_list[0].args[0])
        self.assertIn("api.binance.com", request.call_args_list[1].args[0])

    def test_depth_snapshot_does_not_retry_binance_rate_limit_on_other_host(self):
        response = MockResponse({}, status=429)
        with patch.object(collector.finance, "upstream_get", return_value=response) as request:
            with self.assertRaisesRegex(requests.HTTPError, "upstream failure"):
                collector.snapshot(self.symbol, 1000, threading.Event())
        self.assertEqual(request.call_count, 1)


class MockResponse:
    def __init__(self, value, status=200):
        self.status_code = status
        self.headers = {"Retry-After": "2"}
        self._value = value

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("upstream failure", response=self)

    def json(self):
        return self._value
