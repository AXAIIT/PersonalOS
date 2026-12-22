from unittest.mock import patch

from django.test import SimpleTestCase

from . import finance_spot_content as content


class SpotContentTests(SimpleTestCase):
    pair = {"symbol": "BTCUSDT", "base": "BTC", "quote": "USDT", "name": "Bitcoin"}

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
                                "description": "## Overview\n\nBitcoin is digital money.\n\n## Other\nIrrelevant text."},
                               "time", False)
        profile = content.asset_profile(self.pair)
        self.assertEqual(profile["marketCap"], "100")
        self.assertEqual(profile["volumeRatio"], "25.00")
        self.assertEqual(profile["circulating"], "20")
        self.assertEqual(profile["introduction"], "Bitcoin is digital money.")

    @patch.object(content, "_products", return_value=([], None, False))
    @patch.object(content, "_square_page")
    def test_square_filters_real_coin_mentions_and_deduplicates(self, page, products):
        page.return_value = ({"vos": [
            {"id": "11", "title": "Market update", "subTitle": "Analysis", "coinPairList": ["$BTC "], "date": 100},
            {"id": "12", "title": "BNB update", "tradingPairs": [{"code": "BNB", "symbol": "BNBUSDT"}], "date": 200},
            {"id": "13", "title": "BTC discussion", "hashtagList": ["#BTC "], "date": 300},
        ]}, "time", False)
        result = content.square_posts(self.pair, "latest")
        self.assertEqual([post["id"] for post in result["posts"]], ["13", "11"])
        self.assertEqual(result["posts"][1]["text"], "Analysis")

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
