"""Local reference translations, independent of Django or private rosters."""
from unittest import TestCase

from .finance_us_etf_names import translated_etf_name as translate


class ETFReferenceNamesTests(TestCase):
    def test_same_asset_and_daily_goal_keep_distinct_fund_brands(self):
        # https://www.direxion.com/uploads/AAPU-AAPD-Fact-Sheet.pdf
        # https://graniteshares.com/etfs/ and https://www.rexshares.com/aapx/
        names = {
            translate("GraniteShares 2x Long AAPL Daily ETF"),
            translate("Direxion Daily AAPL Bull 2X ETF"),
            translate("T-Rex 2X Long Apple Daily Target ETF"),
        }
        self.assertEqual(names, {f"苹果每日2倍做多ETF·{s}" for s in ("GraniteShares", "Direxion", "T-Rex")})
        self.assertEqual(translate("Direxion Daily AAPL Bear 1X ETF"), "苹果每日1倍做空ETF·Direxion")
        self.assertEqual(translate("Roundhill AAPL WeeklyPay ETF"), "苹果周配策略ETF·Roundhill")

    def test_explicit_inverse_and_non_integer_leverage(self):
        cases = {
            "Tradr 1.5X Short NVDA Daily ETF": "英伟达每日1.5倍做空ETF·Tradr",
            "Defiance Daily Target 2x Short PLTR ETF": "PLTR每日2倍做空ETF·Defiance",
            "T-REX 2X Inverse Bitcoin Daily Target ETF": "比特币每日2倍做空ETF·T-REX",
            "Direxion Daily S&P 500 Bull 3X ETF": "标普500每日3倍做多ETF·Direxion",
            "Direxion Daily S&P 500 Bear 3X ETF": "标普500每日3倍做空ETF·Direxion",
            "Tradr 2X Long AAOI Daily ETF": "应用光电每日2倍做多ETF·Tradr",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate(source), expected)

    def test_retain_bond_duration_and_unrelated_income_strategies(self):
        cases = {
            "iShares Ultra Short Duration Bond Active ETF": "安硕超短久期债券主动ETF",
            "Vanguard Long-Term Bond ETF": "先锋领航长期债券ETF",
            "VanEck High Yield Muni ETF": "VanEck高收益市政债ETF",
            "iShares 20+ Year Treasury Bond ETF": "安硕20+年期国债ETF",
            "FT Vest High Yield & Target Income ETF": "FT Vest高收益与目标收益ETF",
            "Invesco S&P 500 Equal Weight ETF": "景顺标普500等权ETF",
            "iShares MSCI All Country Asia ex Japan ETF": "安硕MSCI亚洲除日本ETF",
            "Global X NASDAQ 100 Covered Call ETF": "Global X纳斯达克100备兑看涨期权ETF",
            "State Street Multi-Asset Income ETF": "道富多资产收益ETF",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate(source), expected)

    def test_preserve_dates_reset_periods_and_protection_strategy_not_guarantee(self):
        cases = {
            "Innovator Equity Defined Protection ETF - 2 Yr to April 2028": "股票保护策略ETF·2年期·2028年4月·Innovator",
            "Innovator Equity Defined Protection ETF - 6mo Jan/Jul": "股票保护策略ETF·6个月期·1月/7月·Innovator",
            "FT Vest U.S. Equity Deep Buffer ETF - April": "FT Vest美国股票深度缓冲ETF·4月",
            "Innovator Nasdaq-100 10 Buffer ETF Quarterly": "Innovator纳斯达克100·10缓冲ETF·季度",
            "iShares iBonds Dec 2035 Term Corporate ETF": "安硕2035年12月到期公司债ETF",
            "Invesco BulletShares 2028 High Yield Corporate Bond ETF": "景顺2028年到期高收益公司债ETF",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate(source), expected)

    def test_cannot_infer_unidentified_partial_or_damaged_names(self):
        for source in (
            "", "AAPL", "Unknown S&P 500 ETF", "iShares Equity Unidentified ETF",
            "iShares 10  Year Investment Grade Corporate Bond ETF", "Direxion Daily 10-Yr Treasury Bull 3x Shrs",
            "Direxion Daily AAPL Bear 1X ETF Extra", "Tradr 2X Long AAOI Monthly ETF",
            "GraniteShares 2x Long AAPL ETF", "Tradr 2X Short New Asset Daily ETF",
            "ProShares Ultra VIX Short Term Futures ETF", "FT Vest U.S. Equity Buffer ETF - Never",
            "Innovator Equity Defined Protection ETF - 2 Yr to Unknown 2028",
            "Absolute Select Value ETF", "iShares <script> Bond ETF", "iShares " + ("Stock " * 90) + "ETF",
        ):
            with self.subTest(source=source):
                self.assertEqual(translate(source), "")

    def test_daily_multipliers_only_for_documented_proshares_benchmarks(self):
        for full, name in {
            "ProShares Ultra QQQ": "纳斯达克100每日2倍做多ETF·ProShares",
            "ProShares Short S&P500": "标普500每日1倍做空ETF·ProShares",
            "ProShares UltraPro Short Russell2000": "罗素2000每日3倍做空ETF·ProShares",
            "ProShares UltraShort Semiconductors": "半导体每日2倍做空ETF·ProShares",
            "ProShares UltraPro S&P 500": "标普500每日3倍做多ETF·ProShares",
            "ProShares Short 20+ Year Treasury": "20年以上美债每日1倍做空ETF·ProShares",
            "ProShares Ultra Short Duration Bond ETF": "ProShares超短久期债券ETF",
            "BondBloxx Bloomberg Six Month Target Duration US Treasury ETF": "BondBloxx彭博6个月目标久期美国国债ETF",
            "iShares iBonds 1-5 Year Corporate Ladder ETF": "安硕iBonds 1-5年期公司债阶梯ETF",
        }.items():
            self.assertEqual(translate(full), name, full)
        for full in ("ProShares Ultra 20 Year Treasury", "ProShares Short 7 10 Year Treasury",
                     "ProShares Ultra VIX Short-Term Futures ETF", "ProShares Short VIX Short Term Futures ETF",
                     "ProShares UltraPro Semiconductors", "ProShares UltraShort QQQ Monthly ETF"):
            self.assertEqual(translate(full), "", full)
