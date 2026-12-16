"""The reference is the signed-out zh-CN market directory, never a live/account sidebar."""
from hashlib import sha256
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from . import finance, finance_tradfi as tradfi, finance_tradfi_order as order


class SnapshotProjectionTests(SimpleTestCase):
    def test_only_signed_out_observed_pages_are_marked_as_evidence(self):
        # Each prefix is the rendered pages in order, one visible code per
        # line followed by LF. No unobserved tail is claimed as a match.
        for scope, expected in (("us-stock", 480), ("us-etf", 30), ("hk-stock", 30), ("hk-etf", 30)):
            sample = order.EVIDENCE[scope]
            self.assertRegex(sample["observedUtc"], r"^2026-12-16 \d{2}:\d{2}")
            self.assertEqual(sample["sort"], "default")
            self.assertFalse(sample["signedIn"])
            self.assertFalse(sample["completeCapture"])
            prefix = sample["prefix"]
            self.assertEqual(len(prefix), expected)
            self.assertEqual(len(set(prefix)), sample["pages"] * sample["pageSize"])
            self.assertEqual(sha256(("\n".join(prefix) + "\n").encode("ascii")).hexdigest(),
                             sample["prefixSha256"])

    def test_full_capture_requires_both_matching_and_well_formed_checksums(self):
        prefix = ["D"]
        sample = {"prefix": prefix, "fullCapture": {
            "membersSha256": order._codes_sha256(["A", "B", "C", "D"]),
            "orderedSha256": order._codes_sha256(["D", "B", "A", "C"]),
            "permutation": [3, 1, 0, 2],
        }}
        self.assertEqual(order.observed_order({"C", "A", "D", "B"}, sample), ["D", "B", "A", "C"])
        for wrong_members in ({"A", "B", "D", "E"}, {"A", "B", "C", "D", "E"}, {"A", "B", "D"}):
            self.assertEqual(order.observed_order(wrong_members, sample), prefix)
        for change in ({"orderedSha256": "0" * 64}, {"permutation": [3, 0, 0, 2]},
                       {"permutation": [3, 0, 2, 8]}, {"permutation": [3, 0, 1, -1]}):
            broken = sample | {"fullCapture": sample["fullCapture"] | change}
            self.assertEqual(order.observed_order({"A", "B", "C", "D"}, broken), prefix)

    def test_projected_snapshot_marks_only_rows_observed_in_complete_public_list(self):
        evidence = {"prefix": ["D", "OUT"], "fullCapture": {
            "membersSha256": order._codes_sha256(["A", "B", "C", "D"]),
            "orderedSha256": order._codes_sha256(["D", "B"]),
            "permutation": [3, 1],
            "projectedCount": 2,
        }}
        equity = tradfi.BASE_INSTRUMENTS["AAPL"]
        catalog = dict.fromkeys(("B", "A", "D", "C"), equity)
        with patch.object(order, "EVIDENCE", {"us-stock": evidence}):
            result = order.ranked_symbols(catalog, dict.fromkeys(("A", "B", "C", "D")))
            self.assertEqual(list(result), ["D", "B", "A", "C"])
            self.assertEqual([row["defaultRankSource"] for row in result.values()],
                             ["binance_snapshot", "binance_snapshot", "local_catalog", "local_catalog"])
            self.assertEqual(list(order.ranked_symbols({**catalog, "NEW": equity})), ["D", "B", "A", "C", "NEW"])

    def test_full_us_capture_counts_distinguish_public_and_admitted_rows(self):
        for scope in ("us-stock", "us-etf"):
            with self.subTest(scope=scope):
                evidence = order.EVIDENCE[scope]
                capture = evidence["fullCapture"]
                self.assertEqual(capture["observedCount"],
                                 (capture["pages"] - 1) * evidence["pageSize"] + capture["lastPageRows"])
                offsets = capture["permutation"]
                self.assertEqual(len(offsets), capture["projectedCount"])
                self.assertEqual(len(set(offsets)), len(offsets))
                self.assertLessEqual(capture["projectedCount"], capture["observedCount"])
                self.assertLess(max(offsets), capture["projectedCount"] + capture["unseenLocalCount"])

    def test_hong_kong_full_capture_lengths_and_permutations(self):
        for scope, count, pages, last in (("hk-stock", 915, 31, 15), ("hk-etf", 100, 4, 10)):
            capture = order.EVIDENCE[scope]["fullCapture"]
            self.assertEqual(len(capture["permutation"]), count)
            self.assertEqual(set(capture["permutation"]), set(range(count)))
            self.assertEqual((capture["pages"], capture["lastPageRows"]), (pages, last))

    def test_qualified_keys_remain_distinct_and_unknown_rows_keep_input_order(self):
        equity = tradfi.BASE_INSTRUMENTS["AAPL"]
        rows = {"OLD": equity, "XNAS.BZ": {**equity, "displaySymbol": "BZ"}, "NEW": equity,
                "BRK.B": tradfi.BASE_INSTRUMENTS["BRK.B"], "BZ": tradfi.BASE_INSTRUMENTS["BZ"]}
        with patch.object(order, "EVIDENCE", {"us-stock": {"prefix": ["ABSENT", "BZ", "BRK.B"]}}):
            ranked = order.ranked_symbols(rows, {"NEW": {}, "OLD": {}, "BZ": {}})
        self.assertEqual(list(ranked), ["XNAS.BZ", "BRK.B", "NEW", "OLD", "BZ"])
        self.assertEqual([r["defaultRank"] for r in ranked.values()], [1, 2, 3, 4, 1])
        self.assertEqual([r["defaultRankSource"] for r in ranked.values()],
                         ["binance_snapshot"] * 2 + ["local_catalog"] * 3)
        self.assertNotIn("defaultRank", equity)

    def test_ambiguous_display_identity_does_not_drop_or_duplicate_rows(self):
        example = {**tradfi.BASE_INSTRUMENTS["AAPL"], "displaySymbol": "NVDA"}
        ranked = order.ranked_symbols({"X": example, "Y": example})
        self.assertEqual(list(ranked), ["X", "Y"])
        self.assertEqual([r["defaultRank"] for r in ranked.values()], [1, 2])
        self.assertTrue(all(row["defaultRankSource"] == "local_catalog" for row in ranked.values()))


class TradfiDefaultOrderTests(TestCase):
    def test_catalog_template_and_switching_tabs_preview_the_same_first_row(self):
        samples = {"us-stock": ["NVDA", "MU", "ANT", "SPCX", "MSFT", "AAPL"],
                   "us-etf": ["MCVT", "SLVR", "ACII", "LCAP", "STRN", "AAAU"],
                   "hk-stock": ["0700", "0005", "1725", "0001", "0002", "0003"],
                   "hk-etf": ["2800", "2801", "2802", "2807", "2819"]}
        catalog = {}
        for scope, seed in zip(samples, ("AAPL", "QQQ", "0700", "2800")):
            for code in reversed(samples[scope]):
                catalog[code] = dict(tradfi.BASE_INSTRUMENTS[seed], name="Example")
        self.enterContext(self.settings(DEBUG=True))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.enterContext(patch.object(tradfi, "visible_catalog", return_value=catalog))
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", catalog))
        self.enterContext(patch.object(tradfi, "preview_series", return_value={}))
        for scope, expected in samples.items():
            region, kind = scope.split("-")
            params = {"market": "tradfi", "region": region, "type": kind}
            with self.subTest(scope=scope):
                self.assertEqual(self.client.get("/finance/", params).context["symbol"], expected[0])
                for only in ("1", "0"):
                    response = self.client.get("/finance/api/v1/markets/", params | {"directory": "1", "catalog": only})
                    payload = response.json()
                    self.assertEqual(payload["directory"]["symbol"], expected[0])
                    pairs = payload["catalog"]["data"]
                    self.assertEqual(list(pairs), expected)
                    self.assertEqual([row["defaultRank"] for row in pairs.values()], list(range(1, len(expected) + 1)))
                    self.assertTrue(all(row["defaultRankSource"] == "binance_snapshot" for row in pairs.values()))
