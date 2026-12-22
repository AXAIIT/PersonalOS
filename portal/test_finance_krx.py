import os
from datetime import UTC, datetime
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from . import finance_krx as krx
from .finance_tradfi import INSTRUMENTS


# Synthetic data, matching the FSC user guide's XML response format.
def item(day="20260611", code="009150"):
    return (f"<item><basDt>{day}</basDt><srtnCd>{code}</srtnCd><mrktCtg>KOSPI</mrktCtg>"
            "<clpr>102</clpr><fltRt>.47</fltRt><mkp>100</mkp><hipr>104</hipr>"
            "<lopr>99</lopr><trqu>450</trqu></item>")


def payload(*items):
    return ("<response><header><resultCode>00</resultCode></header><body><pageNo>1</pageNo>"
            f"<totalCount>{len(items)}</totalCount><items>{''.join(items)}</items></body></response>").encode()


class KRXDailyTest(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, KOREA_DATA_SERVICE_KEY="test+only/=", KOREA_ETF_DATA_SERVICE_KEY=""))
        self.enterContext(patch.object(krx, "_cache", {}))
        self.enterContext(patch.object(krx, "_retry_at", {}))
        clock = self.enterContext(patch.object(krx, "datetime", wraps=datetime))
        clock.now.return_value = datetime(2026, 6, 12, 14, tzinfo=krx.KST)
        self.connect = self.enterContext(patch.object(krx, "HTTPSConnection"))
        self.server = self.connect.return_value
        self.response = self.server.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = payload(item(), item("20260610"))

    def fetch(self, symbol="009150"):
        result = krx.snapshot(symbol, INSTRUMENTS[symbol])
        self.assertNotIn("test+only", str(result))
        return result

    def test_daily_only_contract_and_cache(self):
        data = self.fetch()
        self.assertEqual((data["session"], data["feed"]), ("eod", "krx-eod"))
        self.assertIsNone(data["quotedAt"])
        self.assertIn("韩国金融委员会", data["source"])
        day = int(datetime(2026, 6, 11, tzinfo=UTC).timestamp() * 1000)
        self.assertEqual(data["rows"], [[day - 86400000, "100", "104", "99", "102", "450"],
                                        [day, "100", "104", "99", "102", "450"]])
        self.assertEqual(data["ticker"], {"price": "102", "value": "450", "high": "104",
                                          "low": "99", "time": day, "change": "0.47", "sessionOpen": "100"})
        data.pop("rows")
        self.assertIn("rows", self.fetch())
        self.connect.assert_called_once_with("apis.data.go.kr", timeout=5)
        method, url = self.server.request.call_args.args
        self.assertEqual(method, "GET")
        self.assertEqual(urlsplit(url).path, "/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2")
        self.assertEqual(parse_qs(urlsplit(url).query), {
            "serviceKey": ["test+only/="], "likeSrtnCd": ["009150"], "mrktCls": ["KOSPI"], "resultType": ["xml"],
            "beginBasDt": ["20250612"], "endBasDt": ["20260612"], "pageNo": ["1"], "numOfRows": ["365"]})
        self.server.close.assert_called_once()

    def test_unsupported_and_unconfigured_do_not_connect(self):
        self.assertEqual(self.fetch("069500")["state"], "unconfigured")
        self.assertEqual(self.fetch("AAPL")["state"], "unsupported")
        bad = {**INSTRUMENTS["009150"], "currency": "USD"}
        self.assertEqual(krx.snapshot("009150", bad)["state"], "unsupported")
        with patch.dict(os.environ, KOREA_DATA_SERVICE_KEY=" "):
            self.assertEqual(self.fetch()["state"], "unconfigured")
        self.connect.assert_not_called()

    def test_invalid_sessions_and_mixed_series_fail_closed(self):
        for content in (payload(), payload(item(code="005930")), payload(item(), item()),
                        payload(item("20260612")), payload(item("20260607")), payload(item("20240101")),
                        payload(item().replace("KOSPI", "KOSDAQ")), payload(item().replace("104", "100")),
                        payload(item().replace("450", "-1")), payload(item().replace(".47", "+")),
                        payload(item()).replace(b"Count>1", b"Count>2"),
                        payload(item()).replace(b"Code>00", b"Code>03"), b"<html>", b"x" * (krx.MAX_BYTES + 1)):
            with self.subTest(content=content[:100]), patch.object(krx, "_cache", {}):
                self.response.read.return_value = content
                self.assertEqual(self.fetch(), {"state": "unavailable"})

    def test_throttle_across_symbols_and_no_redirect(self):
        self.response.status = 302
        self.assertEqual(self.fetch()["state"], "unavailable")
        self.response.status = 429
        self.assertEqual(self.fetch("005930")["state"], "limited")
        self.assertEqual(self.fetch("000660")["state"], "limited")
        self.assertEqual(self.connect.call_count, 2)
        self.response.read.assert_not_called()

    def test_authorization_and_transport_errors_are_redacted(self):
        self.response.status = 403
        self.assertEqual(self.fetch(), {"state": "restricted"})
        self.server.request.side_effect = TimeoutError("serviceKey=test+only/=")
        with patch.dict(os.environ, KOREA_DATA_SERVICE_KEY="new_key"):
            self.assertEqual(self.fetch(), {"state": "unavailable"})
        self.assertEqual(self.connect.call_count, 2)

    def test_xml_gateway_errors_classified_without_leaking_details(self):
        for code, state in (("30", "restricted"), ("22", "limited")):
            with self.subTest(code=code), patch.object(krx, "_cache", {}):
                self.response.read.return_value = (
                    f"<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>{code}</returnReasonCode>"
                    "<errMsg>test+only</errMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
                ).encode()
                self.assertEqual(self.fetch(), {"state": state})
        self.assertEqual(self.fetch("005930"), {"state": "limited"})
        self.assertEqual(self.connect.call_count, 2)

# Synthetic ETF XML. NAV and index close are deliberately distinct.
def etf_item(day="20260611", code="069500", isin="KR7069500007"):
    return (f"<item><basDt>{day}</basDt><srtnCd>{code}</srtnCd><isinCd>{isin}</isinCd>"
            "<clpr>42100</clpr><fltRt>1.05</fltRt><nav>40000.01</nav><mkp>41700</mkp>"
            "<hipr>42600</hipr><lopr>41600</lopr><trqu>45100</trqu><bssIdxClpr>408.21</bssIdxClpr></item>")


class KRXETFTest(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, KOREA_DATA_SERVICE_KEY="stock_key",
                                     KOREA_ETF_DATA_SERVICE_KEY="etf+key/="))
        self.enterContext(patch.object(krx, "_cache", {}))
        self.enterContext(patch.object(krx, "_retry_at", {}))
        clock = self.enterContext(patch.object(krx, "datetime", wraps=datetime))
        clock.now.return_value = datetime(2026, 6, 12, 14, tzinfo=krx.KST)
        self.connect = self.enterContext(patch.object(krx, "HTTPSConnection"))
        self.server = self.connect.return_value
        self.response = self.server.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = payload(etf_item())

    def fetch(self, symbol="069500"):
        result = krx.snapshot(symbol, INSTRUMENTS[symbol])
        self.assertNotIn("etf+key", str(result))
        self.assertNotIn("stock_key", str(result))
        return result

    def test_etf_service_uses_exact_isin_separate_key_and_original_trade_fields(self):
        self.assertTrue(krx.supports("069500", INSTRUMENTS["069500"]))
        value = self.fetch()
        stamp = int(datetime(2026, 6, 11, tzinfo=UTC).timestamp() * 1000)
        self.assertEqual(value["rows"], [[stamp, "41700", "42600", "41600", "42100", "45100"]])
        self.assertEqual(value["ticker"], {"price": "42100", "time": stamp, "high": "42600",
                                           "low": "41600", "value": "45100", "change": "1.05", "sessionOpen": "41700"})
        self.assertEqual((value["session"], value["feed"], value["quotedAt"]), ("eod", "krx-eod", None))
        self.assertEqual(value["sourceUrl"], "https://www.data.go.kr/data/15094806/openapi.do")
        self.assertEqual(self.fetch(), value)
        self.connect.assert_called_once_with("apis.data.go.kr", timeout=5)
        method, uri = self.server.request.call_args.args
        self.assertEqual(method, "GET")
        parts = urlsplit(uri)
        self.assertEqual(parts.path, "/1160100/GetSecuritiesProductInfoService_V2/getETFPriceInfo_V2")
        self.assertEqual(parse_qs(parts.query), {
            "serviceKey": ["etf+key/="], "isinCd": ["KR7069500007"], "resultType": ["xml"],
            "beginBasDt": ["20250612"], "endBasDt": ["20260612"], "pageNo": ["1"], "numOfRows": ["365"]})

    def test_other_etfs_and_stock_credentials_are_not_used(self):
        with patch.dict(os.environ, KOREA_ETF_DATA_SERVICE_KEY=""):
            self.assertEqual(self.fetch(), {"state": "unconfigured"})
        self.assertEqual(self.fetch("SPY"), {"state": "unsupported"})
        self.connect.assert_not_called()

    def test_strict_identity_and_daily_trade_semantics(self):
        for content in (
            payload(etf_item(code="69500")), payload(etf_item(isin="KR7010000009")),
            payload(etf_item().replace("<clpr>42100</clpr>", "")),
            payload(etf_item(), etf_item("20260610", code="111111")),
            payload(etf_item(), etf_item()),
            payload(etf_item(day="20260612")),
            payload(etf_item().replace("45100", "0")),
        ):
            with self.subTest(content=content[:170]), patch.object(krx, "_cache", {}):
                self.response.read.return_value = content
                self.assertEqual(self.fetch(), {"state": "unavailable"})

    def test_etf_quota_isolated_from_stock_service(self):
        self.response.status = 429
        self.assertEqual(self.fetch(), {"state": "limited"})
        self.response.status = 200
        self.response.read.return_value = payload(item())
        self.assertEqual(self.fetch("009150")["state"], "ok")
        self.assertEqual(self.fetch(), {"state": "limited"})
        self.assertEqual(self.connect.call_count, 2)

    def test_new_key_does_not_inherit_cached_permissions(self):
        self.assertEqual(self.fetch()["state"], "ok")
        self.response.status = 403
        with patch.dict(os.environ, KOREA_ETF_DATA_SERVICE_KEY="unapproved"):
            self.assertEqual(self.fetch(), {"state": "restricted"})
        self.response.status = 200
        self.assertEqual(self.fetch()["state"], "ok")
        self.assertEqual(self.connect.call_count, 3)
