import json
from datetime import UTC, date, datetime
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .finance_sessions import coverage_window


INSTRUMENTS = json.loads(Path(__file__).with_name("finance_tradfi_instruments.json").read_text(encoding="utf-8"))
NY = ZoneInfo("America/New_York")
SEOUL = ZoneInfo("Asia/Seoul")


class CoverageWindowTest(TestCase):
    def window(self, symbol, when, zone):
        feed = "krx-eod" if zone == SEOUL else "sip"
        return coverage_window(symbol, INSTRUMENTS[symbol], datetime.fromisoformat(when).replace(tzinfo=zone), feed)

    def test_dates_are_exchange_local_and_dst_is_correct(self):
        # Sunday is not a session; after DST the database's UTC date is not the exchange date.
        now = datetime(2026, 3, 9, 3, 30, tzinfo=UTC)
        am = coverage_window("AAPL", INSTRUMENTS["AAPL"], now, "sip")
        self.assertEqual(am.end, date(2026, 3, 8))
        self.assertEqual(am.expected[-1], date(2026, 3, 6))
        self.assertEqual(am.next_due.astimezone(UTC), datetime(2026, 3, 10, 4, 19, 59, tzinfo=UTC))
        self.assertEqual((am.end - am.start).days, 89)

    def test_early_close_not_holiday_but_provider_not_due_same_day(self):
        before = self.window("QQQ", "2026-11-27T12:59:59", NY)
        closed = self.window("QQQ", "2026-11-27T13:00:00", NY)
        self.assertEqual(before.pending, ())
        self.assertEqual(closed.pending, (date(2026, 11, 27),))
        self.assertEqual(closed.expected[-1], date(2026, 11, 25))
        just_before = self.window("QQQ", "2026-11-28T00:19:58", NY)
        due = self.window("QQQ", "2026-11-28T00:19:59", NY)
        self.assertEqual(just_before.pending, closed.pending)
        self.assertEqual(due.pending, ())
        self.assertEqual(due.expected[-1], date(2026, 11, 27))
        self.assertEqual(closed.next_due.astimezone(UTC), datetime(2026, 11, 28, 5, 19, 59, tzinfo=UTC))

    def test_nasdaq_one_off_and_observed_holidays(self):
        for local, excluded in (("2025-01-13T08:00:00", "2025-01-09"),
                                ("2026-07-06T08:00:00", "2026-07-03"),
                                ("2027-12-27T08:00:00", "2027-12-24")):
            with self.subTest(excluded=excluded):
                win = self.window("AAPL", local, NY)
                self.assertNotIn(date.fromisoformat(excluded), win.expected + win.pending)

    def test_korea_chuseok_and_independence_day_delay(self):
        win = self.window("005930", "2026-09-28T12:59:59", SEOUL)
        self.assertEqual(win.expected[-1], date(2026, 9, 22))
        self.assertEqual(win.pending, (date(2026, 9, 23),))
        self.assertEqual(win.next_due.astimezone(UTC), datetime(2026, 9, 28, 4, tzinfo=UTC))
        win = self.window("005930", "2026-09-28T13:00:00", SEOUL)
        self.assertEqual(win.expected[-1], date(2026, 9, 23))
        self.assertEqual(win.pending, ())
        win = self.window("069500", "2026-08-18T13:00:00", SEOUL)
        self.assertEqual(win.expected[-1], date(2026, 8, 14))

    def test_korea_election_constitution_and_exchange_year_end(self):
        for local, excluded in (("2026-06-04T13:00:00", "2026-06-03"),
                                ("2026-07-20T13:00:00", "2026-07-17"),
                                ("2026-12-31T18:00:00", "2026-12-31")):
            with self.subTest(excluded=excluded):
                win = self.window("069500", local, SEOUL)
                self.assertNotIn(date.fromisoformat(excluded), win.expected + win.pending)
        win = self.window("069500", "2027-01-04T13:00:00", SEOUL)
        self.assertEqual(win.expected[-1], date(2026, 12, 30))

    def test_korea_exam_day_closes_one_hour_later(self):
        before = self.window("005930", "2026-11-19T15:45:00", SEOUL)
        after = self.window("005930", "2026-11-19T16:30:00", SEOUL)
        self.assertEqual(before.pending, ())
        self.assertEqual(after.pending, (date(2026, 11, 19),))

    def test_outside_supported_dates_market_and_feed_remain_unknown(self):
        self.assertIsNone(self.window("005930", "2025-12-31T17:00:00", SEOUL))
        self.assertIsNone(self.window("005930", "2027-01-05T17:00:00", SEOUL))
        self.assertIsNone(self.window("AAPL", "2028-01-03T15:00:00", NY))
        self.assertIsNone(self.window("009150", "2026-12-15T14:00:00", SEOUL))
        now = datetime(2026, 12, 15, 12, tzinfo=UTC)
        self.assertIsNone(coverage_window("AAPL", INSTRUMENTS["AAPL"], now, "iex"))
        self.assertIsNone(coverage_window("AAPL", INSTRUMENTS["QQQ"], now, "sip"))
        self.assertIsNone(coverage_window("AAPL", INSTRUMENTS["AAPL"], now.replace(tzinfo=None), "sip"))
        with patch("portal.finance_sessions.ZoneInfo", side_effect=ZoneInfoNotFoundError):
            self.assertIsNone(coverage_window("AAPL", INSTRUMENTS["AAPL"], now, "sip"))
