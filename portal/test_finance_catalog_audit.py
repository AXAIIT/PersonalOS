from datetime import UTC, datetime
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from . import finance_catalog_audit as audit
from .management.commands import audit_binance_tradfi as command


def data(value):
    return json.dumps(value).encode()


def asset(name, group, venue):
    return {"name": name, "currency": "USD", "timezone": "America/New_York", "group": group, "venue": venue}


class BinanceCatalogAuditTests(SimpleTestCase):
    def setUp(self):
        self.catalog = {
            "AAPL": {**asset("Apple", "美股", "NASDAQ"), "legacy": ["AAPLUSDT"]},
            "QQQ": {**asset("Invesco QQQ", "美股", "NASDAQ"), "legacy": ["QQQUSDT"]},
            "BRK.B": asset("Berkshire Hathaway", "美股", "NYSE"),
        }
        self.nasdaq = (b"Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
                       b"AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\nQQQ|Invesco QQQ Trust|Q|N|N|100|Y|N\n"
                       b"TEST|Test Common Stock|G|Y|N|100|N|N\n"
                       b"File Creation Time: 1215202609:00|||||||\n")
        self.other = (b"ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n"
                      b"BRK-B|Berkshire Hathaway Class B Common Stock|N|BRK.B|N|100|N|BRK.B\n"
                      b"GLDM|SPDR Gold MiniShares Trust|P|GLDM|Y|100|N|GLDM\n"
                      b"WARN.W|Example Warrant|N|WARN.W|N|100|N|WARN.W\n"
                      b"File Creation Time: 1215202609:00|||||||\n")

    def test_equities_require_real_listing_and_type_not_derivative_ticker_guess(self):
        raw = data({"timezone": "UTC", "symbols": [{"symbol": s, "tradability": "BUY_SELL"}
                    for s in ("AAPL", "QQQ", "BRK-B", "GLDM", "WARN.W", "TEST", "UNKNOWN")] +
                    [{"symbol": "DELISTED", "tradability": "SELL"}]})
        directory = audit.listing_directory(self.nasdaq, self.other)
        report = audit.stocks_report(raw, self.catalog, directory)
        self.assertEqual(report["identityMatched"], ["AAPL", "BRK.B"])
        self.assertEqual([row["symbol"] for row in report["missingVerified"]], ["GLDM"])
        self.assertEqual(report["missingVerified"][0]["group"], "ETF")
        self.assertEqual(report["identityMismatch"][0]["official"]["group"], "ETF")
        self.assertEqual(report["needsIdentityReview"], ["TEST", "UNKNOWN", "WARN.W"])
        self.assertEqual(report["sellOnlyOrUnavailable"], ["DELISTED"])
        self.assertEqual(report["sourceSha256"], audit.digest(raw))

    def test_no_auth_or_empty_placeholder_is_not_a_complete_snapshot(self):
        with self.assertRaises(ValueError):
            audit.stocks_report(data({"timezone": "UTC", "symbols": []}), self.catalog, {})
        with self.assertRaises(ValueError):
            audit.listing_directory(self.nasdaq.split(b"File Creation Time")[0], None)
        with patch.dict(os.environ, {"BINANCE_STOCKS_CATALOG_KEY": ""}), patch.object(command.requests, "get") as fetch:
            with self.assertRaisesRegex(CommandError, "只读"):
                call_command("audit_binance_tradfi", "--fetch", "stocks")
            fetch.assert_not_called()

    def test_exchange_reference_alone_does_not_establish_binance_availability(self):
        index = audit.build_report(instruments=self.catalog, inputs={"nasdaq": self.nasdaq, "other": self.other})
        self.assertNotIn("directUSStocks", index)
        self.assertEqual(index["listingDirectories"]["other"]["sourceFileCreated"], "1215202609:00")
        self.assertEqual(index["usExchangeReference"]["identityMatched"], ["AAPL", "BRK.B"])
        self.assertEqual(index["usExchangeReference"]["identityMismatch"], ["QQQ"])
        self.assertNotIn("GLDM", str(index))

    def test_reference_cli_no_key_no_binance_requests_or_writes(self):
        with patch.dict(os.environ, {"BINANCE_STOCKS_CATALOG_KEY": "not-for-nasdaq"}), \
                patch.object(command.finance_tradfi, "INSTRUMENTS", self.catalog), \
                patch.object(command, "fetch", side_effect=[self.nasdaq, self.other]) as fetch:
            output = io.StringIO()
            call_command("audit_binance_tradfi", "--fetch", "nasdaq", "other", stdout=output)
            self.assertEqual([c.args for c in fetch.call_args_list], [("nasdaq", ""), ("other", "")])
            self.assertNotIn("directUSStocks", json.loads(output.getvalue()))
            self.assertNotIn("not-for-nasdaq", output.getvalue())
            with self.assertRaises(CommandError):
                call_command("audit_binance_tradfi", "--as-of", "2026-12-15T02:00:00Z", "--fetch", "nasdaq")
            with self.assertRaises(CommandError):
                call_command("audit_binance_tradfi", "--as-of", "2026-12-15")
            self.assertEqual(fetch.call_count, 2)

    def test_directory_conflict_bad_timestamp_and_truncation_rejected(self):
        footer = b"File Creation Time:"
        conflict = self.nasdaq.replace(footer, b"AAPL|Apple Inc. - Common Stock|Q|N|N|100|Y|N\n" + footer)
        for raw in (conflict, self.nasdaq.replace(b"12152026", b"13152026"),
                    self.nasdaq + b"X|X\n", self.nasdaq.replace(b"Q|N|N|100", b"Q|N"),
                    self.nasdaq.replace(b"|NextShares", b"|ETF")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                audit.listing_directory(raw, None)
        # The real otherlisted.txt footer is one column shorter than its data rows.
        self.assertTrue(audit.listing_directory(None, self.other.replace(b"|||||||\n", b"||||||\n")))
        for name in ("Example - New York Registry Shares", "Example - Common Shares", "Example ADS",
                     "Example - American Depository Shares", "Example Class A Subordinate Voting Shares"):
            self.assertEqual(audit.company_class(name, "N"), "美股")
        for name in ("Example Inc.", "Example Preferred Stock", "Example ADR Warrant", "Example Common Stock Rights"):
            self.assertIsNone(audit.company_class(name, "N"))

    def test_as_of_excludes_future_listings_delistings_and_future_statuses(self):
        as_of = datetime(2026, 12, 15, tzinfo=UTC)
        ms = int(as_of.timestamp() * 1000)
        rows = [{"symbol": "AAPL", "tradability": "BUY_SELL", "listingTime": ms + 1},
                {"symbol": "QQQ", "tradability": "BUY", "listingTime": ms - 1, "delistingTime": ms},
                {"symbol": "BRK-B", "tradability": "SELL"},
                {"symbol": "GLDM", "tradability": "BUY", "listingTime": ms, "delistingTime": None},
                {"symbol": "BAD", "tradability": "BUY", "tradabilityUpdateTime": ms + 1}]
        stocks = data({"timezone": "UTC", "symbols": rows})
        with TemporaryDirectory() as root, patch.object(command.finance_tradfi, "INSTRUMENTS", self.catalog):
            for name, raw in (("stocks", stocks), ("nasdaq", self.nasdaq), ("other", self.other)):
                (Path(root) / name).write_bytes(raw)
            output = io.StringIO()
            call_command("audit_binance_tradfi", "--stocks-file", Path(root) / "stocks",
                         "--nasdaq-file", Path(root) / "nasdaq", "--other-file", Path(root) / "other",
                         "--as-of", "2026-12-15T08:00:00+08:00", stdout=output)
            report = json.loads(output.getvalue())["directUSStocks"]
        self.assertEqual(report["timeExclusions"], {"AAPL": "notYetListed", "QQQ": "delisted", "BAD": "futureStatus"})
        self.assertEqual(report["listingTimeUnspecified"], ["BAD", "BRK-B"])
        self.assertEqual(report["buyable"], 1)
        self.assertEqual(report["missingVerified"][0]["symbol"], "GLDM")
        self.assertNotIn("BRK.B", report["localNotInSnapshot"])

    def test_bad_epochs_and_duplicate_canonical_codes_are_not_a_snapshot(self):
        directory = audit.listing_directory(None, self.other)
        first = {"symbol": "BRK-B", "tradability": "BUY"}
        cases = [[first, {**first, "symbol": "BRK.B", "tradability": "SELL"}],
                 [{**first, "listingTime": True}], [{**first, "listingTime": 4, "delistingTime": 1}],
                 [{**first, "tradabilityUpdateTime": "123"}]]
        for rows in cases:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                audit.stocks_report(data({"timezone": "UTC", "symbols": rows}), self.catalog, directory)

    def test_contracts_tokens_and_direct_equity_count_kept_separate(self):
        tokens = audit.tokenized_report(data([{"assetCode":"AAPLB", "underlyingEquitySymbol":"AAPL",
                                              "multiplierValid":True}]), self.catalog)
        self.assertEqual(tokens["entries"][0]["underlying"], "AAPL")
        rows = [{"symbol": "AAPLUSDT", "status":"TRADING", "contractType":"PERPETUAL",
                 "quoteAsset":"USDT", "underlyingType":"EQUITY"},
                {"symbol": "QQQUSD1", "status":"TRADING", "contractType":"PERPETUAL",
                 "quoteAsset":"USD1", "underlyingSubType":["ETF"]},
                {"symbol": "1000000BABYDOGEUSDT", "status":"TRADING", "contractType":"PERPETUAL",
                 "quoteAsset":"USDT", "underlyingType":"COIN"}]
        result = audit.futures_report(data({"symbols": rows}), self.catalog)
        self.assertEqual(result["matchedLegacyContracts"], {"AAPLUSDT": "AAPL"})
        self.assertEqual(result["unmappedTaggedOrAmbiguous"][0]["contract"], "QQQUSD1")
        self.assertEqual(result["explicitlyTagged"], 2)
        self.assertNotIn("1000000BABYDOGEUSDT", str(result))

    def test_only_documented_get_no_redirect_key_not_returned(self):
        fixture = data({"timezone":"UTC","symbols":[{"symbol":"AAPL","tradability":"BUY_SELL"}]})
        response = Mock(status_code=200, iter_content=Mock(return_value=[fixture]))
        context = Mock()
        context.__enter__ = Mock(return_value=response)
        context.__exit__ = Mock(return_value=False)
        with patch.dict(os.environ, {"BINANCE_STOCKS_CATALOG_KEY": "local-value"}), patch.object(
                command.requests,"get",return_value=context) as fetch:
            output = io.StringIO()
            call_command("audit_binance_tradfi", "--fetch", "stocks", stdout=output)
            self.assertNotIn("local-value", output.getvalue())
            kwargs = fetch.call_args.kwargs
            self.assertEqual(fetch.call_args.args, (audit.STOCKS_URL,))
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["headers"], {"X-MBX-APIKEY":"local-value"})
            self.assertEqual(json.loads(output.getvalue())["directUSStocks"]["buyable"], 1)

    def test_offline_comparison_keeps_input_bytes_immutable_and_has_no_network(self):
        with TemporaryDirectory() as root, patch.object(command.requests, "get") as fetch:
            paths = [Path(root)/n for n in ("stocks.json", "nasdaq.txt", "other.txt")]
            raw = data({"timezone":"UTC","symbols":[{"symbol":"GLDM","tradability":"BUY_SELL"}]})
            for path, content in zip(paths, (raw,self.nasdaq,self.other), strict=True):
                path.write_bytes(content)
            output = io.StringIO()
            call_command("audit_binance_tradfi", "--stocks-file", paths[0],
                         "--nasdaq-file", paths[1], "--other-file", paths[2], stdout=output)
            result = json.loads(output.getvalue())
            self.assertIn("本机文件", result["inputMode"]["stocks"])
            self.assertIn("GLDM", output.getvalue())
            self.assertEqual(paths[0].read_bytes(), raw)
            fetch.assert_not_called()


class PublishedBinanceCatalogTests(SimpleTestCase):
    def test_historical_announcement_delta_remains_in_the_archive_master(self):
        from . import finance_tradfi as tradfi
        path = Path(__file__).with_name("finance_catalog_provenance.json")
        report = json.loads(path.read_text(encoding="utf-8"))
        self.assertIs(report["complete"], False)
        self.assertEqual(report["binancePerps"]["httpStatus"], 451)
        self.assertEqual(report["totals"]["verifiedAdditions"], 209)
        self.assertEqual(report["totals"]["catalogEntries"], 461)
        self.assertLessEqual(report["totals"]["catalogEntries"], len(tradfi.INSTRUMENTS))
        for symbol, provenance in report["additions"].items():
            self.assertIn(symbol, tradfi.INSTRUMENTS)
            self.assertNotIn("legacy", tradfi.INSTRUMENTS[symbol])
            for event in provenance["binance"]:
                self.assertIn(event["source"], report["sources"])
        for symbol in ("IQQ", "GLDM", "GBTC", "GGOV", "2800", "3033"):
            self.assertEqual(tradfi.INSTRUMENTS[symbol]["group"], "ETF")
        self.assertEqual(tradfi.INSTRUMENTS["0939"]["venue"], "HKEX")
        self.assertEqual(tradfi.INSTRUMENTS["ANT"]["listed"], "2026-11-19")
        self.assertNotIn("ZHONGJIB", tradfi.INSTRUMENTS)
        self.assertEqual(report["tokenizedCrosswalk"]["ZHONGJIB"]["underlying"], "3308")
