import hashlib
import io
import json
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from django.test import SimpleTestCase

from . import finance_spot_candles as archive


class SpotCandleArchiveTest(SimpleTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(DATA_ROOT=root))
        self.day = archive.stamp(date(2025, 1, 2))

    def row(self, opened, microseconds=False):
        closed = opened + 59_999
        if microseconds:
            opened *= 1000
            closed = closed * 1000 + 999
        return [opened, "10", "11", "9", "10", "6", closed, "60", 2, "3", "30", "0"]

    def test_full_fields_and_gap_boundaries_are_saved(self):
        rows = [self.row(self.day, True), self.row(self.day + 120_000, True)]
        self.assertEqual(archive.save_day("BTCUSDT", "1m", self.day, rows, "official", "digest"), 2)
        self.assertEqual(archive.save_day("BTCUSDT", "1m", self.day, rows, "official", "digest"), 2)
        with closing(archive.connection(readonly=True)) as db:
            record = db.execute("SELECT count, first_open, last_open, body, digest, gaps FROM candle_days").fetchone()
        normalized = archive.decode_day(record[:5])
        self.assertEqual(normalized[0], self.row(self.day))
        self.assertEqual(json.loads(record[-1])[0], [self.day + 60_000, self.day + 120_000])
        self.assertEqual(archive.window("BTCUSDT", "1m", self.day, self.day + 180_000)["data"],
                         [self.row(self.day)[:6], self.row(self.day + 120_000)[:6]])
        self.assertIsNone(archive.window("BTCUSDT", "1m", self.day - 60_000, self.day + 180_000))

    def test_checksum_and_microsecond_zip(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as result:
            result.writestr("BTCUSDT-1m-2025-01-02.csv", ",".join(map(str, self.row(self.day, True))))
        payload = stream.getvalue()
        checksum = hashlib.sha256(payload).hexdigest()
        check_response = Mock(status_code=200, text=checksum + " expected.zip")
        file_response = Mock(status_code=200, content=payload)
        session = Mock()
        session.get.side_effect = [check_response, file_response]
        self.assertEqual(archive.import_zip(session, "BTCUSDT", "1m", "2025-01-02", monthly=False,
                                            wanted={self.day}), {self.day})
        session.get.side_effect = [Mock(status_code=200, text="a" * 64), file_response]
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            archive.import_zip(session, "BTCUSDT", "1m", "2025-01-02", monthly=False, wanted={self.day})

    def test_invalid_batch_does_not_change_existing_day(self):
        row = self.row(self.day)
        archive.save_day("BTCUSDT", "1m", self.day, [row], "official", "digest")
        with self.assertRaises(ValueError):
            archive.save_day("BTCUSDT", "1m", self.day, [row, row], "official", "digest")
        self.assertEqual(archive.window("BTCUSDT", "1m", self.day, self.day + 60_000)["data"], [row[:6]])
