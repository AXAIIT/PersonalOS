from unittest.mock import patch

from django.test import TestCase

from . import finance, finance_tradfi as tradfi


class TradfiDirectoryTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(DEBUG=True))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.entries = {code: tradfi.BASE_INSTRUMENTS[code] for code in ("AAPL", "QQQ", "0700", "2800")}
        self.entries["2956"] = {"name": "Neutral Hong Kong security", "group": "香港证券", "venue": "HKEX",
                                "currency": "HKD", "timezone": "Asia/Hong_Kong", "exchangeCode": "02956"}
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", tradfi.INSTRUMENTS | self.entries))
        self.enterContext(patch.object(tradfi, "visible_catalog", return_value=self.entries))
        bars = {(code, "1d"): {"ticker": {"price": "9"}} for code in self.entries}
        self.enterContext(patch.object(tradfi, "series_rows", return_value=bars))

    def test_only_tradfi_gets_region_type_tabs_existing_navigation_stays(self):
        homepage = self.client.get("/finance/")
        self.assertContains(homepage, 'data-market="spot" data-symbol="BTCUSDT"')
        self.assertNotContains(homepage, 'aria-label="市场地区"')
        response = self.client.get("/finance/?market=tradfi")
        self.assertContains(response, 'data-market="tradfi" data-symbol="AAPL"')
        self.assertEqual(response.context["directory_region"], "us")
        self.assertEqual(response.context["directory_type"], "stock")
        for label in ("传统金融", "美股", "港股", "股票", "ETF"):
            self.assertContains(response, label)
        for kept in ("?market=spot", "/finance/paper-trading/", "/finance/strategy/"):
            self.assertContains(response, kept)
        self.assertNotContains(response, "data-asset>")

        hk = self.client.get("/finance/?market=tradfi&region=hk&type=etf")
        self.assertContains(hk, 'data-market="tradfi" data-symbol="2800"')
        self.assertContains(hk, 'href="/finance/?market=tradfi&amp;region=hk&amp;type=etf" aria-current="page"')
        self.assertEqual(hk.context["directory_region"], "hk")
        self.assertEqual(hk.context["directory_type"], "etf")

    def test_scoped_catalog_and_ticker_use_intersection_of_region_and_confirmed_type(self):
        for region, security, expected in (("us", "stock", "AAPL"), ("us", "etf", "QQQ"),
                                           ("hk", "stock", "0700"), ("hk", "etf", "2800")):
            with self.subTest(region=region, type=security):
                params = {"market": "tradfi", "region": region, "type": security}
                scoped = self.client.get("/finance/api/v1/markets/", params).json()
                self.assertEqual(set(scoped["catalog"]["data"]), {expected})
                self.assertEqual(set(scoped["ticker"]["data"]), {expected})
                only_directory = self.client.get("/finance/api/v1/markets/", params | {"catalog": "1"}).json()
                self.assertEqual(set(only_directory["catalog"]["data"]), {expected})
                self.assertIsNone(only_directory["ticker"])
        existing = self.client.get("/finance/api/v1/markets/?market=tradfi").json()
        self.assertEqual(set(existing["catalog"]["data"]), set(self.entries))

    def test_empty_category_never_previews_a_security_from_another_category(self):
        with patch.object(tradfi, "visible_catalog", return_value={"QQQ": self.entries["QQQ"]}):
            response = self.client.get("/finance/?market=tradfi")
            self.assertEqual(response.context["symbol"], "")
            scoped = self.client.get("/finance/api/v1/markets/?market=tradfi&region=us&type=stock").json()
            self.assertEqual(scoped["catalog"]["data"], {})
            self.assertEqual(scoped["ticker"]["data"], {})

    def test_existing_bookmarks_still_open_without_menu_entries(self):
        self.assertEqual(self.client.get("/finance/?market=spot").status_code, 200)
        self.assertEqual(self.client.get("/finance/market/spot/BTCUSDT/").status_code, 200)
        self.assertEqual(self.client.get("/finance/paper-trading/").status_code, 200)
        self.assertEqual(self.client.get("/finance/strategy/").status_code, 200)
        self.assertEqual(self.client.get("/finance/market/tradfi/2956/").status_code, 200)
        detail = self.client.get("/finance/market/tradfi/2800/")
        self.assertContains(detail, 'data-symbol="2800"')
        self.assertNotContains(detail, 'class="finance-back"')
