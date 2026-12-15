"""Bounded, offline regular-session calendars for the four daily-coverage pilots.

These dates reflect published schedules, not confirmation of a trade or a
security-specific suspension. A missing bar cannot establish a suspension.
Review one-off notices and extend the bounds before adding newer years.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


DAY = timedelta(days=1)
LOOKBACK = 90

# Nasdaq regular U.S. sessions, including the special Jan 9, 2025 closure.
# https://www.nasdaqtrader.com/content/technicalsupport/2025tradingcalendar.pdf
# https://ir.nasdaq.com/news-releases/news-release-details/nasdaq-announces-closure-its-us-markets-honor-national-day-0
# https://www.nasdaq.com/market-activity/stock-market-holiday-schedule
_US_CLOSED = frozenset(map(date.fromisoformat, """
2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18 2025-05-26
2025-06-19 2025-07-04 2025-09-01 2025-11-27 2025-12-25
2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25
2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25
2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31
2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24
""".split()))
_US_EARLY = frozenset(map(date.fromisoformat, """
2025-07-03 2025-11-28 2025-12-24 2026-11-27 2026-12-24 2027-11-26
""".split()))

# KOSPI closures: national holidays, the KRX-specific May 1 and Dec 31,
# and the exchange notices for the June 3 election and Constitution Day.
# https://astro.kasi.re.kr/kor/life/post/calendarData?year=2026
# https://law.krx.co.kr/las/RefBon.jsp?lawid=000109&lawkd=A&pubdt=20230719&pubno=0000021440&reflinkchk=Y
# https://kind.krx.co.kr/external/2026/05/20/000110/20260520000197/32154.htm
# https://strn.krx.co.kr/corebbs5/BHPSTRN0401/list
# KRX's 2026 disclosure calendar also specifies Dec 31–Jan 3 closed, Jan 4 open:
# https://kind.krx.co.kr/external/dst/notice/11637/%5B%ED%95%9C%EA%B5%AD%EA%B1%B0%EB%9E%98%EC%86%8C%5D%202026%EB%85%84%20%EC%98%AC%EB%B9%BC%EB%AF%B8%EA%B3%B5%EC%8B%9C%20%EC%95%88%EB%82%B4.pdf
_KR_CLOSED = frozenset(map(date.fromisoformat, """
2026-01-01 2026-02-16 2026-02-17 2026-02-18 2026-03-02
2026-05-01 2026-05-05 2026-05-25 2026-06-03 2026-07-17 2026-08-17
2026-09-24 2026-09-25 2026-10-05 2026-10-09
2026-12-25 2026-12-31 2027-01-01
""".split()))
# https://kind.krx.co.kr/external/2026/11/05/000141/20261105000216/99303.htm
_KR_LATE = date(2026, 11, 19)
_US_RANGE = date(2025, 1, 1), date(2027, 12, 31)
_KR_RANGE = date(2026, 1, 1), date(2027, 1, 4)
_KST = timezone(timedelta(hours=9))
_SYMBOLS = {
    "AAPL": ("NASDAQ", "USD", "America/New_York", "美股", "sip"),
    "QQQ": ("NASDAQ", "USD", "America/New_York", "ETF", "sip"),
    "005930": ("KRX", "KRW", "Asia/Seoul", "韩国股票", "krx-eod"),
    "069500": ("KRX", "KRW", "Asia/Seoul", "ETF", "krx-eod"),
}


@dataclass(frozen=True)
class CoverageWindow:
    start: date        # Inclusive first reviewed trading-calendar date in the lookback.
    end: date          # Inclusive exchange-local wall date, not the last market close.
    expected: tuple[date, ...]  # Scheduled closes already due from the named feed.
    pending: tuple[date, ...]   # Scheduled closes completed, publication not yet due.
    next_due: datetime | None   # Earliest known future publication threshold.


def _open(day, closed):
    return day.weekday() < 5 and day not in closed


def _close(day, kr):
    if kr:
        return time(16, 30) if day == _KR_LATE else time(15, 30)
    return time(13) if day in _US_EARLY else time(16)


def _due(day, kr, zone, end):
    # Use the same ~00:20 ET barrier as the Alpaca adapter: the previous NY
    # date's 23:59:59 must be at least 20 minutes old for its Basic SIP query.
    if not kr:
        return datetime.combine(day + DAY, time(0, 19, 59), zone)
    # KRX data via FSC usually publishes on the following business day,
    # after 13:00 KST. This is an expected threshold, not a delivery SLA.
    # Stock: https://www.data.go.kr/data/15094808/openapi.do
    # ETF: https://www.data.go.kr/data/15094806/openapi.do
    following = day + DAY
    while following <= end:
        if _open(following, _KR_CLOSED):
            return datetime.combine(following, time(13), zone)
        following += DAY
    return None


def coverage_window(symbol, instrument, now, feed):
    """Return expected/pending session dates; unknown outside the verified scope."""
    identity = _SYMBOLS.get(symbol)
    if (not identity or tuple(instrument.get(k) for k in ("venue", "currency", "timezone", "group"))
            != identity[:4] or feed != identity[4] or now.utcoffset() is None):
        return None
    kr = feed == "krx-eod"
    try:
        zone = _KST if kr else ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        return None
    local = now.astimezone(zone)
    today = local.date()
    first, last = _KR_RANGE if kr else _US_RANGE
    if not first <= today <= last:
        return None
    start = max(first, today - DAY * (LOOKBACK - 1))
    if instrument.get("listed"):
        start = max(start, date.fromisoformat(instrument["listed"]))
    if start > today:
        return None
    closed = _KR_CLOSED if kr else _US_CLOSED
    expected, pending = [], []
    next_due = None
    day = start
    while day <= last:
        if _open(day, closed):
            due = _due(day, kr, zone, last)
            if next_due is None and due is not None and due > local:
                next_due = due
            if day <= today and local >= datetime.combine(day, _close(day, kr), zone):
                (expected if due is not None and local >= due else pending).append(day)
        if day >= today and next_due is not None:
            break
        day += DAY
    return CoverageWindow(start, today, tuple(expected), tuple(pending), next_due)
