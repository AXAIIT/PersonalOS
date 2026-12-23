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
        url = "/finance/my/"
        self.assertEqual(self.client.get(url, HTTP_HOST="127.0.0.1").status_code, 302)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url, HTTP_HOST="127.0.0.1", HTTP_X_FORWARDED_FOR="127.0.0.1").status_code, 404)
        snapshot.assert_not_called()
        snapshot.return_value = {
            "updated": timezone.now(), "total": Decimal("20"),
            "wallets": [{"id": "0", "name": "资金", "amount": Decimal("20"),
                         "detail": True, "assets": []}],
        }
        response = self.client.get(url, HTTP_HOST="127.0.0.1")
        self.assertContains(response, "资产总览")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertContains(self.client.get(url + "?wallet=0", HTTP_HOST="127.0.0.1"), "资金钱包")

    @patch.object(binance.vault, "load", return_value=("key", "secret"))
    @patch.object(binance, "signed_get")
    def test_wallet_snapshot_uses_decimal_and_retains_real_funding_balance(self, signed_get, load):
        signed_get.side_effect = [
            [{"walletName": "Funding", "balance": "123.45", "activate": True,
              "assetBalances": [{"asset": "USDT", "free": "100.25", "locked": "1.00"}]},
             {"walletName": "Spot", "balance": "0.05", "activate": True, "assetBalances": []}],
            {"accountType": "SPOT", "balances": [{"asset": "BTC", "free": "0.00000050", "locked": "0"}]},
        ]
        result = binance.fetch()
        self.assertEqual(result["total"], Decimal("123.50"))
        self.assertEqual(result["wallets"][0]["assets"][0]["total"], Decimal("101.25"))
        self.assertEqual(result["wallets"][1]["assets"][0]["total"], Decimal("0.00000050"))
        load.assert_called_once_with(binance.TARGET)
