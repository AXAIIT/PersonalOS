from unittest.mock import patch

from django.test import SimpleTestCase

from . import finance_spot_content as content


class SpotContentTests(SimpleTestCase):
    pair = {"symbol": "BTCUSDT", "base": "BTC", "quote": "USDT", "name": "Bitcoin"}

    @patch.object(content, "_cached")
    def test_capital_flow_preserves_binance_buckets_and_rejects_wrong_period(self, cached):
        data = {"symbol": "BTCUSDT", "capitalFlowPeriod": "HOUR_1", "updateTimestamp": 1797912852000,
                "totalBuyTakerFlow": "7.5", "totalBuyMakerFlow": "6.25", "totalNetInflow": "1.25"}
        for label, buy, sell, net in (("Big", "5.0", "4.25", "0.75"), ("Medium", "2.5", "2.0", "0.5"),
                                       ("Small", "0", "0", "0")):
            data.update({f"buyTaker{label}Volume": buy, f"buyMaker{label}Volume": sell,
                         f"{label.lower()}VolumeNetInflow": net})
        cached.return_value = (data, "time", True)
        flow = content.capital_flow("BTCUSDT", "HOUR_1")
        self.assertEqual([row["size"] for row in flow["rows"]], ["big", "medium", "small", "total"])
        self.assertEqual(flow["rows"][0], {"size": "big", "buy": "5.0", "sell": "4.25", "net": "0.75"})
        self.assertTrue(flow["stale"])
        self.assertIsNone(content.capital_flow("BTCUSDT", "DAY_1"))
        self.assertIsNone(content.capital_flow("ETHUSDT", "HOUR_1"))

    @patch.object(content, "_cached")
    def test_chinese_description_validates_asset_and_language(self, cached):
        detail = {"id": 404, "slug": "bitcoin", "symbol": "BTC", "description": "Bitcoin"}
        data = {"id": "bitcoin", "symbol": "btc", "description": {"zh": "比特币的中文介绍。"}}
        cached.return_value = (data, "time", False)
        self.assertEqual(content._chinese_intro(detail), "比特币的中文介绍。")
        data["symbol"] = "bch"
        self.assertEqual(content._chinese_intro(detail), "")
        data["symbol"], data["description"]["zh"] = "btc", "English only"
        self.assertEqual(content._chinese_intro(detail), "")

    @patch.object(content, "_cmc_markets_page")
    def test_cmc_identity_uses_binance_pair_not_ambiguous_symbol(self, page):
        page.return_value = ({"slug": "binance", "numMarketPairs": 3, "marketPairs": [
            {"exchangeSlug": "unrelated", "category": "spot", "baseSymbol": "BTC", "quoteSymbol": "USDT", "baseCurrencyId": 99},
            {"exchangeSlug": "binance", "category": "spot", "baseSymbol": "BTC", "quoteSymbol": "USDC", "baseCurrencyId": 1},
            {"exchangeSlug": "binance", "category": "spot", "baseSymbol": "BTC", "quoteSymbol": "USDT", "baseCurrencyId": 1},
        ]}, "time", False)
        self.assertEqual(content._cmc_identity(self.pair), 1)

    @patch.object(content, "_cached")
    @patch.object(content, "_cmc_identity", return_value=1)
    @patch.object(content, "_products")
    def test_asset_profile_returns_actual_global_metrics_and_project_intro(self, products, identity, cached):
        products.return_value = ([{"s": "BTCUSDT", "b": "BTC", "q": "USDT", "an": "Bitcoin", "cs": 20}], "time", False)
        cached.return_value = ({"id": 1, "name": "Bitcoin", "symbol": "BTC",
                                "statistics": {"marketCap": 100, "volume24h": 25, "circulatingSupply": 20,
                                               "maxSupply": 21, "totalSupply": 20, "rank": 1},
                                "description": "## 概览\n\n比特币是一种数字货币。\n\n## 其他\n无关内容。"},
                               "time", False)
        profile = content.asset_profile(self.pair)
        self.assertEqual(profile["marketCap"], "100")
        self.assertEqual(profile["volumeRatio"], "25.00")
        self.assertEqual(profile["circulating"], "20")
        self.assertEqual(profile["introduction"], "比特币是一种数字货币。")

    @patch.object(content, "_square_page")
    def test_square_preserves_shared_upstream_order_and_deduplicates(self, page):
        page.return_value = ({"vos": [
            {"id": "11", "title": "BTC update", "subTitle": "Analysis", "date": 100},
            {"id": "12", "title": "BNB update", "date": 200},
            {"id": "11", "title": "Duplicate", "date": 300},
            {"id": "13", "title": "General news", "date": 400},
        ]}, "time", False)
        result = content.square_posts("latest", 2)
        page.assert_called_once_with("latest", 3)
        self.assertEqual([post["id"] for post in result["posts"]], ["11", "12", "13"])
        self.assertEqual(result["posts"][0]["text"], "Analysis")
        self.assertEqual(result["nextPage"], 3)
        page.return_value = ({"vos": []}, "time", False)
        self.assertIsNone(content.square_posts("latest", 3)["nextPage"])

    @patch.object(content, "_cached")
    def test_post_detail_reads_actual_plain_text_and_filters_image_hosts(self, cached):
        cached.return_value = ({"id": "11", "title": "Test", "bodyTextOnly": "Original public post",
                                "displayName": "Author", "createTime": 1000,
                                "imageList": ["https://public.bnbstatic.com/a.png", "https://other.invalid/a.png"]},
                               "time", False)
        result = content.square_post("11")
        self.assertEqual(result["text"], "Original public post")
        self.assertEqual(result["images"], ["https://public.bnbstatic.com/a.png"])
        self.assertIsNone(content.square_post("12"))
