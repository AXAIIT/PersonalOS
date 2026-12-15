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
        self.enterContext(patch.dict(os.environ, KOREA_DATA_SERVICE_KEY="test+only/="))
        self.enterContext(patch.object(krx, "_cache", {}))
        self.enterContext(patch.object(krx, "_retry_at", 0))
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
                                          "low": "99", "time": day, "change": "0.47"})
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
        self.assertEqual(self.fetch("069500")["state"], "unsupported")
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
