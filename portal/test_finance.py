import gzip
import json
import sqlite3
from collections import OrderedDict
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase

from . import finance, finance_history, finance_tradfi


class FinanceTest(SimpleTestCase):
    def setUp(self):
        self.mock_catalog = self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.enterContext(patch.object(finance, "_cache", OrderedDict()))
        self.enterContext(patch.object(finance, "_backoff_until", {}))

    @patch("portal.finance.upstream_get")
    def test_catalog_and_detail_use_only_public_data_and_keep_decimal_precision(self, get):
        exchange = {"symbols": [
            {"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT",
             "status": "TRADING", "isSpotTradingAllowed": True,
             "baseAssetPrecision": 8, "quoteAssetPrecision": 8, "orderTypes": ["LIMIT", "MARKET"],
             "filters": [{"filterType": "PRICE_FILTER", "tickSize": "0.00000001"},
                         {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
                         {"filterType": "NOTIONAL", "minNotional": "5"}]},
            {"symbol": "PAUSEDUSDT", "status": "HALT", "isSpotTradingAllowed": True},
        ]}
        ticker = {"lastPrice": "0.00000010", "priceChangePercent": "-0.01", "quoteVolume": "2.5",
                  "highPrice": "0.00000012", "lowPrice": "0.00000009", "closeTime": 25,
                  "volume": "12.5", "count": 15}
        payloads = {
            "exchangeInfo": exchange, "ticker/24hr": ticker, "klines": [[0, *["0.1"] * 5]],
            "depth": {"lastUpdateId": 23, "bids": [["1", "2"]], "asks": [["3", "4"]]},
            "trades": [{"id": 88, "price": "0.00000010", "qty": "5", "time": 24, "isBuyerMaker": True}],
        }
        get.side_effect = lambda url, **kwargs: Mock(
            status_code=200, json=Mock(return_value=payloads[url.split("/api/v3/")[1].split("?")[0]]))
        response = self.client.get("/finance/api/v1/market/spot/BTCUSDT/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["interval"], "1d")
        self.assertEqual(response.json()["pair"]["name"], "比特币")
        self.assertEqual(response.json()["pair"]["quote_name"], "泰达币")
        self.assertEqual(response.json()["ticker"]["data"]["price"], "0.00000010")
        self.assertEqual(response.json()["ticker"]["data"]["volume"], "12.5")
        self.assertEqual(response.json()["ticker"]["data"]["trades"], 15)
        self.assertEqual(response.json()["pair"]["rules"]["minNotional"], "5")
        self.assertEqual(response.json()["pair"]["rules"]["tickSize"], "0.00000001")
        self.assertEqual(response.json()["depth"]["data"]["sequence"], 23)
        self.assertTrue(response.json()["trades"]["data"][0]["sell"])
        self.assertIn("exchangeInfo?symbol=BTCUSDT&", get.call_args_list[0].args[0])
        for call in get.call_args_list:
            self.assertTrue(call.args[0].startswith(finance.SPOT + "/api/v3/"))
            self.assertFalse(call.kwargs["allow_redirects"])
        self.assertEqual(self.client.get("/finance/api/v1/market/spot/PAUSEDUSDT/").status_code, 404)
        self.assertEqual(self.client.get("/finance/api/v1/market/spot/BTCUSDT/?interval=99m").status_code, 400)
        self.assertEqual(self.client.post("/finance/api/v1/market/spot/BTCUSDT/").status_code, 405)
        self.assertEqual(get.call_count, 6)

    @patch("portal.finance.upstream_get")
    def test_spot_catalog_keeps_all_quotes_and_requires_active_spot_permission(self, get):
        def pair(symbol, base, quote, allowed=True, status="TRADING"):
            return {"symbol": symbol, "baseAsset": base, "quoteAsset": quote,
                    "status": status, "isSpotTradingAllowed": allowed}
        get.return_value = Mock(status_code=200, json=Mock(return_value={"symbols": [
            pair("BTCUSDT", "BTC", "USDT"), pair("BTCUSDC", "BTC", "USDC"),
            pair("FOOTRY", "FOO", "TRY"), pair("ONLYMARGIN", "M", "USDT", False),
            pair("FUTURE", "F", "USDT", "true"), pair("SUSPENDED", "S", "USDT", status="HALT"),
        ]}))
        result = self.client.get("/finance/api/v1/markets/?market=spot&catalog=1").json()
        self.assertEqual(set(result["catalog"]["data"]), {"BTCUSDT", "BTCUSDC", "FOOTRY"})
        self.assertIn("permissions=SPOT", get.call_args.args[0])
        self.assertIn("symbolStatus=TRADING", get.call_args.args[0])
        self.assertEqual(get.call_args.kwargs["timeout"], (4, 12))

    @patch("portal.finance.upstream_get")
    def test_request_backoff_and_last_good_snapshot_survive_failure(self, get):
        get.side_effect = [
            Mock(status_code=200, json=Mock(return_value=[1])),
            Mock(status_code=429, headers={"Retry-After": "120"}),
            requests.exceptions.SSLError("unavailable"),
        ]
        first = finance.snapshot("klines", {"symbol": "BTCUSDT"}, 0, list)
        limited = finance.snapshot("klines", {"symbol": "BTCUSDT"}, 5, list)
        self.assertEqual(limited["time"], first["time"])
        self.assertEqual(limited["data"], first["data"])
        self.assertTrue(limited["stale"])
        self.assertEqual(finance.snapshot("trades", {}, 5, list)["state"], "limited")
        self.assertEqual(finance.snapshot("ticker", {}, 5, list, market="tradfi")["state"], "unavailable")
        self.assertEqual(get.call_count, 3)

    @patch("portal.finance.upstream_get", return_value=Mock(status_code=451))
    def test_restricted_market_and_disabled_module(self, get):
        with TemporaryDirectory() as work, self.settings(DATA_ROOT=Path(work)):
            response = self.client.get("/finance/api/v1/markets/?market=spot&catalog=1")
            self.assertEqual(response.json()["catalog"]["state"], "restricted")
            self.assertIsNone(response.json()["ticker"])
            get.assert_called_once()
        self.mock_catalog.return_value = False
        for url in ("/finance/", "/finance/strategy/", "/finance/strategy/dollar-cost-averaging/",
                    "/finance/market/spot/BTCUSDT/",
                    "/finance/api/v1/markets/"):
            self.assertEqual(self.client.get(url).status_code, 404)

    @patch("portal.finance.upstream_get")
    def test_tradfi_uses_original_market_and_preserves_missing_values(self, get):
        from .management.commands.import_tradfi_history import Importer, dated

        with TemporaryDirectory() as work, self.settings(DATA_ROOT=Path(work)):
            with closing(sqlite3.connect(finance_tradfi.archive_path())) as db, db:
                for table in finance_tradfi.TABLES:
                    db.execute(table)
                importer = Importer(Path(work), db)
                importer.add("SPCX", [("2026-06-12", "150", "176", "149", "161", 100),
                                      ("2026-06-15", "161", "165", "155", "159", None)],
                             "Nasdaq", "https://www.nasdaq.com/market-activity/stocks/spcx/historical", "原股成交")
                importer.add("CL", [("2020-04-20", None, None, None, "-36.98", None)],
                             "FRED", "https://fred.stlouisfed.org/series/DCOILWTICO", "参考价", kind="reference")
                bar = [("2026-06-12", "150", "176", "149", "161", 100)]
                with self.assertRaisesRegex(ValueError, "Invalid exchange trading series"):
                    importer.add("SPCX", bar, "Binance", "https://data.binance.vision/", "合约")
                with self.assertRaisesRegex(ValueError, "Invalid exchange trading series"):
                    importer.add("SPCX", bar, "Nasdaq", "https://www.nasdaq.com/", "成交", unit="USDT")
                with self.assertRaisesRegex(ValueError, "Invalid exchange trading series"):
                    importer.add("QQQ", bar, "Nasdaq", "https://www.nasdaq.com/", "净值", price_type="nav")
                with self.assertRaisesRegex(ValueError, "Invalid exchange trading series"):
                    importer.add("QQQ", bar, "Yahoo Finance", "https://finance.yahoo.com/quote/TQQQ/history/", "成交")
                # An older archive with a source of the wrong product must also be excluded on read.
                db.execute("INSERT INTO series VALUES (?,?,?)", ("QQQ", "1d",
                           '{"coverage":{"kind":"ohlcv","unit":"USD","url":"https://data.binance.vision/"},'
                           '"ticker":{"price":"150"}}'))
            response = self.client.get("/finance/api/v1/markets/?market=tradfi").json()
            items = response["catalog"]["data"]
            self.assertEqual(items["SPCX"]["currency"], "USD")
            self.assertEqual(items["SPCX"]["assetType"], "stock")
            self.assertNotIn("quote", items["SPCX"])
            self.assertNotIn("SPCXUSD1", items)
            self.assertEqual(items["QQQ"]["group"], "ETF")
            self.assertEqual(items["QQQ"]["assetType"], "etf")
            self.assertNotIn("QQQ", response["ticker"]["data"])
            for legacy in ("SPCXUSD1", "SPCXUSDT"):
                self.assertRedirects(self.client.get(f"/finance/market/tradfi/{legacy}/"),
                                     "/finance/market/tradfi/SPCX/", fetch_redirect_response=False)
                self.assertEqual(self.client.get(f"/finance/api/v1/market/tradfi/{legacy}/").status_code, 404)
            detail = self.client.get("/finance/api/v1/market/tradfi/SPCX/", {"interval": "1M"}).json()
            self.assertEqual(detail["candles"]["priceType"], "exchange_trade")
            self.assertEqual(detail["candles"]["data"], [[dated("2026-06-01"), "150", "176", "149", "159", None]])
            self.assertEqual(detail["candles"]["missingVolume"], 1)
            chart = self.client.get("/finance/api/v1/market/tradfi/CL/").json()
            self.assertEqual(chart["candles"]["data"], [[dated("2020-04-20"), None, None, None, "-36.98", None]])
            self.assertEqual(self.client.get("/finance/api/v1/market/tradfi/OPENAI/").json()["candles"]["state"], "unavailable")
            self.assertEqual(self.client.get("/finance/api/v1/market/tradfi/QQQ/").json()["candles"]["state"],
                             "unavailable")
            self.assertEqual(self.client.get("/finance/api/v1/market/tradfi/BTCUSDT/").status_code, 404)
            get.assert_not_called()

    @patch("portal.finance.snapshot")
    @patch("portal.finance.catalog")
    def test_chart_and_activity_fetch_independently(self, catalog, snapshot):
        catalog.return_value = {"state": "ok", "data": {"BTCUSDT": {"symbol": "BTCUSDT"}}}
        snapshot.return_value = {"state": "ok", "data": [], "time": None, "padding": "x" * 200}
        url = "/finance/api/v1/market/spot/BTCUSDT/"
        chart = self.client.get(url, {"part": "chart"}, headers={"accept-encoding": "gzip"})
        self.assertEqual(chart.headers["Content-Encoding"], "gzip")
        self.assertIn(b'"candles"', gzip.decompress(chart.content))
        self.assertEqual({call.args[0] for call in snapshot.call_args_list}, {"ticker/24hr", "klines"})
        self.assertEqual(next(call.args[1]["interval"] for call in snapshot.call_args_list
                              if call.args[0] == "klines"), "1d")
        snapshot.reset_mock()
        explicit = self.client.get(url, {"part": "chart", "interval": "15m"}).json()
        self.assertEqual(explicit["interval"], "15m")
        self.assertEqual({call.args[1]["interval"] for call in snapshot.call_args_list
                          if call.args[0] == "klines"}, {"15m", "1d"})
        snapshot.reset_mock()
        activity = self.client.get(url, {"part": "activity"}).json()
        self.assertEqual(set(activity), {"pair", "interval", "depth", "trades"})
        self.assertEqual({call.args[0] for call in snapshot.call_args_list}, {"depth", "trades"})
        self.assertEqual(self.client.get(url, {"part": "bad"}).status_code, 400)

    @patch("portal.finance.snapshot")
    @patch("portal.finance.archived_daily", return_value=None)
    @patch("portal.finance.time", return_value=172800 + 60)
    def test_daily_candle_is_independent_of_rolling_ticker_and_selected_period(self, clock, archive, snapshot):
        today = 2 * finance.DAY
        daily = [today, "100", "105", "99", "103", "7"]
        previous = [today - finance.DAY, "104", "110", "97", "100", "8"]

        def get(path, params, *args, **kwargs):
            if path == "ticker/24hr":
                data = {"price": "103", "change": "-2.00"}
            elif params["interval"] == "1d":
                data = [daily] if params["limit"] == 1 else [previous, daily]
            else:
                data = [[today, "102", "105", "102", "103", "1"]]
            return {"state": "ok", "data": data}

        snapshot.side_effect = get
        for symbol in ("BTCUSDT", "ETHUSDC", "BNBUSDT"):
            for interval in ("1d", "15m", "2d", "1w"):
                with self.subTest(symbol=symbol, interval=interval):
                    result = finance.detail_snapshot(symbol, interval, part="chart")
                    self.assertEqual(result["dailyCandle"], daily)
                    self.assertEqual(result["ticker"]["data"]["change"], "-2.00")
        clock.return_value += 86400
        self.assertIsNone(finance.detail_snapshot("BTCUSDT", "1d", part="chart")["dailyCandle"])

    @patch("portal.finance.snapshot")
    @patch("portal.finance.time", return_value=172800 + 60)
    def test_spot_list_daily_opens_are_batched_and_rolling_change_is_replaced(self, clock, snapshot):
        today = 2 * finance.DAY
        symbols = {f"COIN{i}USDT" for i in range(103)} | {"\u5e01\u5b89USDT"}
        stale = "COIN0USDT"
        missing = "COIN1USDT"

        def fetch(path, params, ttl, normalize, **kwargs):
            if path == "klines":
                self.assertEqual(params["symbol"], missing)
                return {"data": normalize([[today, "22", "22", "22", "22", "0"]])}
            self.assertEqual(path, "ticker/tradingDay")
            self.assertEqual(params["timeZone"], "0")
            self.assertNotIn("\\u", params["symbols"])
            batch = json.loads(params["symbols"])
            self.assertLessEqual(len(batch), 100)
            return {"data": normalize([
                {"symbol": code, "openTime": today - finance.DAY if code == stale else today,
                 "openPrice": "100", "count": 0 if code == missing else 3} for code in batch
            ])}

        snapshot.side_effect = fetch
        quotes = {code: {"price": "103", "change": "-2", "time": today + 60000,
                         "value": "15"} for code in symbols}
        quotes["OUTSIDE"] = quotes[stale]
        quotes["COIN2USDT"] = {**quotes["COIN2USDT"], "price": "95", "change": "4"}
        result = finance.spot_market_changes(quotes, symbols)
        self.assertEqual(set(result), symbols)
        self.assertEqual(snapshot.call_count, 3)
        self.assertIsNone(result[stale]["change"])
        self.assertEqual(Decimal(result[missing]["change"]), 0)
        self.assertEqual(result[missing]["dailyClose"], "22")
        self.assertEqual(Decimal(result["COIN2USDT"]["change"]), -5)
        self.assertEqual(Decimal(result["COIN3USDT"]["change"]), 3)
        self.assertEqual(result["COIN3USDT"]["value"], "15")
        self.assertEqual(result["COIN3USDT"]["dailyDate"], today)

    @patch("portal.finance.market_context")
    @patch("portal.finance.daily_chart_snapshot")
    @patch("portal.finance.time", return_value=400 * finance.DAY / 1000 + 60)
    def test_spot_statistics_selects_exact_utc_reference_days(self, clock, daily, context):
        today = 400 * finance.DAY
        records = [[today - days * finance.DAY, "100", "105", "90", str(days + 100), "7"]
                   for days in (365, 180, 90, 31, 7, 1, 0)]
        daily.return_value = {"state": "ok", "time": "snapshot", "data": records}
        context.return_value = ({"symbol": "BTCUSDT"}, {"state": "ok"})
        response = self.client.get("/finance/api/v1/market/spot/BTCUSDT/?part=statistics").json()
        result = response["statistics"]
        self.assertEqual(result["date"], today)
        self.assertEqual(result["references"], {"7": "107", "90": "190", "180": "280", "365": "465"})
        self.assertEqual(result["days"], records[-3:])
        daily.assert_called_once_with("spot", "BTCUSDT", 367)

    @patch("portal.finance.finance_spot_content.capital_flow")
    @patch("portal.finance.snapshot")
    @patch("portal.finance.market_context")
    def test_spot_flow_history_uses_the_selected_period(self, context, snapshot, capital):
        context.return_value = ({"symbol": "BTCUSDT"}, {"state": "ok"})
        capital.return_value = None
        snapshot.return_value = {"state": "ok", "data": []}
        url = "/finance/api/v1/market/spot/BTCUSDT/?part=flow"
        for period, interval in (("MINUTE_15", "15m"), ("HOUR_1", "1h"), ("HOUR_4", "4h"), ("DAY_1", "1d")):
            response = self.client.get(url + "&period=" + period)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(snapshot.call_args.args[1]["interval"], interval)
            capital.assert_called_with("BTCUSDT", period)
        self.assertEqual(self.client.get(url + "&period=bad").status_code, 400)

    @patch("portal.finance.finance_spot_content.square_posts")
    @patch("portal.finance.market_context")
    def test_shared_square_no_longer_needs_a_market_lookup(self, market_context, square_posts):
        square_posts.return_value = {"posts": [{"id": "100"}], "state": "ok", "nextPage": 3}
        url = "/finance/api/v1/square/"
        result = self.client.get(url, {"kind": "hot", "page": "2"})
        self.assertEqual(result.json()["posts"], [{"id": "100"}])
        square_posts.assert_called_once_with("hot", 2)
        self.assertEqual(self.client.get(url, {"kind": "unsupported"}).status_code, 400)
        self.assertEqual(self.client.get(url, {"page": "48"}).status_code, 400)
        self.assertEqual(self.client.get(url, {"post": "bad"}).status_code, 400)
        market_context.assert_not_called()

    def test_retired_finance_routes_are_unavailable(self):
        for path in ("/finance/services/", "/finance/account/", "/finance/api/v1/account/balances/"):
            self.assertEqual(self.client.get(path).status_code, 404)
        for market in ("usdm", "coinm", "options", "alpha"):
            for path in (f"/finance/?market={market}", f"/finance/market/{market}/BTCUSDT/",
                         f"/finance/api/v1/markets/?market={market}", f"/finance/api/v1/market/{market}/BTCUSDT/"):
                self.assertEqual(self.client.get(path).status_code, 404)

    @patch("portal.finance.upstream_get")
    @patch("portal.finance.market_context")
    def test_history_reuses_local_closed_window_and_reports_source_start(self, context, upstream):
        context.return_value = ({"symbol": "BTCUSDT"}, {"state": "ok"})
        first = int(datetime(2020, 1, 1, tzinfo=UTC).timestamp() * 1000)
        day = finance_history.DAY
        candles = [[first + i * day, "1", "3", "1", "2", "7"] for i in range(3)]
        upstream.side_effect = lambda url, **kw: Mock(status_code=200, json=Mock(
            return_value=candles[:1] if "startTime=0" in url else candles))
        with TemporaryDirectory() as work:
            with self.settings(DATA_ROOT=Path(work)):
                url = "/finance/api/v1/history/spot/BTCUSDT/"
                query = {"interval": "1d", "before": first + 3 * day}
                initial = self.client.get(url, query).json()
                self.assertEqual(initial["data"], candles)
                self.assertEqual(initial["earliest"], first)
                self.assertIsNone(initial["nextBefore"])
                self.assertEqual(initial["cache"], "saved")
                finance._cache.clear()
                repeat = self.client.get(url, query).json()
                self.assertEqual(repeat["cache"], "local")
                self.assertEqual(repeat["data"], candles)
                self.assertEqual(upstream.call_count, 3)
                self.assertEqual(self.client.get(url, {"before": "invalid"}).status_code, 400)
                self.assertEqual(self.client.get("/finance/api/v1/history/tradfi/XAUUSDT/",
                                                 {**query, "interval": "1s"}).status_code, 400)

    def test_derived_periods_use_utc_open_high_low_close_and_total_volume(self):
        sample = [[60_000, "8", "9", "7", "9", "3"], [120_000, "9", "12", "8", "11", "5"],
                  [180_000, "11", "13", "10", "10", "7"]]
        self.assertEqual(finance_history.display_rows(sample, "2m", trim_first=True),
                         [[120_000, "9", "13", "8", "10", "12"]])
        self.assertEqual(finance_history.display_rows(sample, "line"), sample)
        with self.assertRaises(ValueError):
            finance_history.candle_rows([[60_000, "8", "9", "7", "10", "3"]])
        with self.assertRaises(ValueError):
            finance_history.candle_rows(sample[:2] + [sample[0]])

    @patch("portal.finance.upstream_get")
    def test_archived_history_reads_closed_days_without_binance(self, get):
        from time import time

        day = finance_history.DAY
        end = int(time() * 1000) // day * day
        first = end - 910 * day
        rows = [[opened, "1", "3", "1", "2", "7"] for opened in range(first, end, day)]
        with TemporaryDirectory() as work, self.settings(DATA_ROOT=Path(work)):
            finance_history.save_daily_archive("spot", "BTCUSDT", end, rows, finance.timestamp())
            pair = {"symbol": "BTCUSDT", "base": "BTC", "quote": "USDT"}
            finance_history.save_daily_catalog("spot", {"data": {"BTCUSDT": pair}})
            self.assertEqual(finance_history.archived_daily("spot", "BTCUSDT")["data"], rows)
            self.assertEqual(finance_history.archived_daily("spot", "BTCUSDT", 300)["data"], rows[-300:])
            response = self.client.get("/finance/api/v1/history/spot/BTCUSDT/",
                                       {"interval": "1d", "before": end}).json()
            self.assertEqual(response["earliest"], first)
            self.assertEqual(response["cache"], "local")
            self.assertEqual(response["data"][-1][0], end - day)
            chart = self.client.get("/finance/api/v1/market/spot/BTCUSDT/",
                                    {"interval": "1d", "part": "chart", "closed": "1"}).json()
            self.assertEqual(chart["pair"], {**pair, "name": "比特币", "quote_name": "泰达币"})
            self.assertEqual(chart["candles"]["data"], rows[-300:])
            self.assertEqual(chart["candles"]["cache"], "local")
            get.assert_not_called()
            today = [end, "2", "4", "1", "3", "7"]
            get.return_value = Mock(status_code=200, json=Mock(return_value=[today]))
            chart = finance.daily_chart_snapshot("spot", "BTCUSDT", 300)
            self.assertEqual(chart["data"], [*rows[-299:], today])
            self.assertIn("limit=1&startTime=", get.call_args.args[0])
            tomorrow = [end + day, "3", "5", "2", "4", "8"]
            get.return_value = Mock(status_code=200, json=Mock(return_value=[today, tomorrow]))
            with patch.object(finance, "time", return_value=(end + day) / 1000):
                chart = finance.daily_chart_snapshot("spot", "BTCUSDT", 300)
            self.assertEqual(chart["data"][-2:], [today, tomorrow])
            self.assertEqual(finance_history.archived_daily("spot", "BTCUSDT")["data"], [*rows, today])

    def test_reused_ticker_excludes_previous_instrument(self):
        from .management.commands.backfill_finance_daily import BinanceDaily

        day = finance_history.DAY
        with TemporaryDirectory() as work, self.settings(DATA_ROOT=Path(work)):
            for market, symbol in (("spot", "LUNAUSDT"), ("tradfi", "NUUSDT")):
                with self.subTest(market=market, symbol=symbol):
                    listed = finance.history_start(market, symbol)
                    old = [listed - day, "1", "3", "1", "2", "7"]
                    current = [listed, "14", "15", "13", "14", "20"]
                    cutoff = listed + day
                    finance_history.save_daily_archive(market, symbol, cutoff, [old, current], finance.timestamp())
                    course = BinanceDaily()
                    with patch.object(course, "page", return_value=[]):
                        course.collect(market, symbol, cutoff, False)
                    self.assertEqual(finance_history.archived_daily(market, symbol)["data"], [current])
