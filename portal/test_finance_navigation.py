from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from . import finance


class FinanceSubmoduleTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(DEBUG=True))

    def test_existing_binance_routes_and_tabs_keep_their_paths(self):
        for suffix, expected in (("", "spot"), ("?market=tradfi&region=hk&type=etf", "tradfi")):
            with self.subTest(suffix=suffix):
                page = self.client.get(reverse("finance") + suffix)
                self.assertContains(page, 'aria-current="page">币安</a>')
                market_path = "/finance/market/?market=tradfi" if expected == "tradfi" else "/finance/market/"
                self.assertContains(page, f'href="{market_path}">市场</a>')
                self.assertContains(page, 'data-market="' + expected + '"')
                self.assertContains(page, 'href="/finance/strategy/">投资策略</a>')
                self.assertContains(page, 'href="/finance/paper-trading/">模拟交易</a>')
        bookmark = self.client.get(reverse("finance-market", args=["tradfi", "0700"]))
        self.assertContains(bookmark, 'data-symbol="0700"')
        self.assertNotContains(bookmark, 'class="finance-nav"')
        self.assertNotContains(bookmark, 'class="finance-back"')
        for tab in ("quote", "info", "data", "square"):
            self.assertContains(bookmark, f'data-instrument-tab="{tab}"')
            self.assertContains(bookmark, f'data-instrument-pane="{tab}"')
        self.assertContains(bookmark, 'data-session-rows')
        self.assertContains(bookmark, 'data-square-kind="hk"')
        self.assertNotContains(bookmark, 'data-profile="concentration"')

    def test_spot_detail_uses_instrument_navigation_only(self):
        page = self.client.get("/finance/market/spot/BTCUSDT/")
        self.assertEqual(page.status_code, 200)
        for tab in ("quote", "info", "data", "square"):
            self.assertContains(page, f'data-instrument-tab="{tab}"')
            self.assertContains(page, f'data-instrument-pane="{tab}"')
        self.assertNotContains(page, 'class="finance-back"')
        self.assertNotContains(page, 'class="finance-nav"')
        self.assertNotContains(page, 'data-quick-period')
        self.assertContains(page, 'data-period-menu')
        self.assertNotContains(page, 'data-spot-resource')
        self.assertNotContains(page, 'data-square-link')
        self.assertContains(page, 'data-profile="marketCap"')
        self.assertContains(page, 'data-square-feed')
        self.assertContains(self.client.get("/finance/?market=spot"), 'class="finance-nav"')

    def test_traditional_stock_details_render_dated_issuer_disclosures(self):
        # The deployment's HK roster supplies 0388. Give the isolated fixture
        # the same issuer identity when its local roster is absent.
        if "0388" not in finance.tradfi.INSTRUMENTS:
            hkex = {**finance.tradfi.INSTRUMENTS["0700"], "name": "HKEX"}
            self.enterContext(patch.dict(finance.tradfi.INSTRUMENTS, {"0388": hkex}))
        for symbol, values in (
            ("AAPL", ("14,532,182,000", "955,227,784", "14,660,000,000", "2026-10-23")),
            ("NVDA", ("24,000,000,000", "1,540,600,742", "31,409 亿 USD", "2026-12-09")),
            ("0700", ("9,090,558,139", "22.5%", "达到 25%", "2026-11-30", 'data-issuer-fact="public-float">—')),
            ("0388", ("1,264,891,344", "99.77%", "5,170 亿 HKD", "6.17%")),
        ):
            with self.subTest(symbol=symbol):
                page = self.client.get(f"/finance/market/tradfi/{symbol}/")
                for value in values:
                    self.assertContains(page, value)
                self.assertContains(page, "核对资料")
        other_stock = self.client.get("/finance/market/tradfi/MSFT/")
        self.assertContains(other_stock, "暂无已核实的中文公司介绍")
        self.assertNotContains(self.client.get("/finance/market/tradfi/QQQ/"), "data-issuer-profile")

    def test_market_page_loads_its_board_without_blocking_on_catalog(self):
        with patch.object(finance.tradfi, "visible_catalog") as tradfi, patch.object(finance, "catalog") as spot:
            response = self.client.get(reverse("finance-market-home"))
            self.assertContains(response, 'aria-current="page">市场</a>')
            self.assertContains(response, 'data-market-board')
            self.assertContains(response, 'portal/finance-market.js')
            self.assertNotContains(response, 'data-markets')
            self.assertNotContains(response, 'portal/finance.js')
            self.assertNotContains(response, '打开币安官网')
            self.assertContains(response, 'href="/finance/">币安</a>')
            tradfi.assert_not_called()
            spot.assert_not_called()

    def test_traditional_market_summary_uses_the_original_market_endpoint(self):
        page = self.client.get(reverse("finance-market-home"), {"market": "tradfi"})
        self.assertContains(page, 'data-endpoint="/finance/api/v1/markets/?market=tradfi&amp;board=1"')
        self.assertContains(page, "交易日涨跌")
        self.assertContains(page, "成交量榜")

    @patch("portal.finance_tradfi_news.market_news")
    def test_traditional_news_routes_to_the_selected_market_and_validates_pagination(self, news):
        api = reverse("finance-api-square")
        news.return_value = {"state": "ok", "posts": [], "nextPage": None}
        response = self.client.get(api, {"market": "tradfi", "kind": "hk", "page": "2"})
        self.assertEqual(response.status_code, 200)
        news.assert_called_once_with("hk", 2)
        for query in ({"kind": "hot"}, {"page": "-1"}):
            response = self.client.get(api, {"market": "tradfi", **query})
            self.assertEqual(response.status_code, 400)

    def test_public_simplified_chinese_directory_link_matches_selected_group(self):
        for region in ("us", "hk"):
            for kind, segment in (("stock", "Stocks"), ("etf", "ETFs")):
                with self.subTest(region=region, kind=kind):
                    page = self.client.get(reverse("finance"), {"market": "tradfi", "region": region, "type": kind})
                    self.assertContains(page, '不代表中国大陆账号的可交易范围')
                    self.assertContains(page, f'https://www.binance.com/zh-CN/markets/tradfi-{region.upper()}-{segment}')
