from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from . import finance_binance_account as binance


@override_settings(DEBUG=True, PROFILE="test", HTTPS_HOST="", ALLOWED_HOSTS=["127.0.0.1"])
class BinanceAccountTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_superuser("account-owner", password="test-password")

    @patch.object(binance, "snapshot")
    def test_private_wallet_route(self, snapshot):
        url = "/finance/my/binance/"
        self.assertEqual(self.client.get(url, HTTP_HOST="127.0.0.1").status_code, 302)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url, HTTP_HOST="127.0.0.1", HTTP_X_FORWARDED_FOR="127.0.0.1").status_code, 404)
        landing = self.client.get("/finance/my/", HTTP_HOST="127.0.0.1")
        self.assertContains(landing, 'href="/finance/my/binance/"')
        self.assertRedirects(self.client.get("/finance/my/?wallet=0", HTTP_HOST="127.0.0.1"),
                             "/finance/my/binance/?wallet=0", fetch_redirect_response=False)
        snapshot.assert_not_called()
        snapshot.return_value = {
            "updated": timezone.now(), "total": Decimal("20"), "uid": "12345", "vip_level": 0,
            "wallets": [{"id": "0", "name": "资金", "amount": Decimal("20"),
                         "detail": True, "assets": [
                             {"asset": "EQ_SPY", "name": "EQ_SPY", "total": Decimal("0.01"),
                              "valuation": Decimal("7"), "free": Decimal("0.01"), "locked": Decimal(0),
                              "freeze": Decimal(0), "withdrawing": Decimal(0)},
                             {"asset": "USDC", "name": "USDC", "total": Decimal("1"),
                              "valuation": Decimal("1"), "free": Decimal(1), "locked": Decimal(0),
                              "freeze": Decimal(0), "withdrawing": Decimal(0)},
                         ]}],
        }
        response = self.client.get(url, HTTP_HOST="127.0.0.1")
        self.assertContains(response, "预估总资产")
        self.assertContains(response, "12345")
        self.assertContains(response, "普通用户")
        self.assertContains(response, "tradfi-spy.svg")
        self.assertContains(response, "spot-usdc")
        self.assertContains(response, "持仓币种")
        self.assertNotContains(landing, "account-entry-arrow")
        self.assertNotContains(response, "更新于")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertContains(self.client.get(url + "?wallet=0", HTTP_HOST="127.0.0.1"), "资金钱包")

    @patch.object(binance.vault, "load", return_value=("key", "secret"))
    @patch.object(binance, "signed_get")
    def test_wallet_snapshot_uses_decimal_and_retains_real_funding_balance(self, signed_get, load):
        signed_get.side_effect = [
            [{"walletName": "Funding", "balance": "123.45", "activate": True,
              "assetBalances": [{"asset": "USDT", "free": "100.25", "locked": "1.00", "btcValuation": "101.25"}]},
             {"walletName": "Spot", "balance": "0.05", "activate": True, "assetBalances": []}],
            [{"walletName": "Funding", "balance": "0.0012345"},
             {"walletName": "Spot", "balance": "0.0000005"}],
            {"accountType": "SPOT", "uid": 12345, "balances": [{"asset": "BTC", "free": "0.00000050", "locked": "0"}]},
            {"vipLevel": 0},
        ]
        result = binance.fetch()
        self.assertEqual(result["total"], Decimal("123.50"))
        self.assertEqual(result["uid"], "12345")
        self.assertEqual(result["vip_level"], 0)
        self.assertEqual(result["total_btc"], Decimal("0.0012350"))
        self.assertEqual(result["wallets"][0]["assets"][0]["valuation"], Decimal("101.25"))
        self.assertEqual(result["wallets"][0]["assets"][0]["total"], Decimal("101.25"))
        self.assertEqual(result["wallets"][1]["assets"][0]["total"], Decimal("0.00000050"))
        load.assert_called_once_with(binance.TARGET)
