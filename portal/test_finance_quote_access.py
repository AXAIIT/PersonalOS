from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.test import RequestFactory, SimpleTestCase

from . import finance


class QuoteAccessTests(SimpleTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(PROFILE="local", HTTPS_HOST="", DEBUG=True, DATA_ROOT=root,
                                        TRADFI_PROJECT_DATA=root, ALLOWED_HOSTS=["127.0.0.1", "localhost",
                                                                                "[::1]", "peer.test"]))
        self.enterContext(patch("portal.public.modules", return_value=[]))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.credentials = self.enterContext(patch("portal.finance_alpaca._credentials"))
        self.factory = RequestFactory()
        self.admin = User(is_active=True, is_superuser=True)

    def page(self, state, user=None, path="/finance/?market=tradfi", **meta):
        request = self.factory.get(path, **{"HTTP_HOST": "127.0.0.1:8780", **meta})
        request.user = user if user is not None else AnonymousUser()
        self.assertEqual(finance.local_finance_preview(request), state == "ready")
        response = finance.market_template(request, "tradfi")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        if state == "ready":
            self.assertContains(response, "data-live-quote")
            self.assertNotContains(response, "data-quote-access")
        else:
            self.assertNotContains(response, "data-live-quote")
            self.assertContains(response, f'data-quote-access="{state}"')
        self.credentials.assert_not_called()
        return response

    def test_login_returns_to_current_board_or_detail_without_copying_query_secrets(self):
        response = self.page("login", path="/finance/?market=tradfi&region=hk&type=etf&unrelated=do-not-copy")
        self.assertContains(response, "当前未登录")
        self.assertContains(response, "data-quote-login")
        self.assertNotContains(response, "do-not-copy")
        self.assertContains(response, "next=%2Ffinance%2F%3Fmarket%3Dtradfi%26region%3Dhk%26type%3Detf")
        path = "/finance/market/tradfi/NVDA/"
        detail = self.client.get(path + "?unrelated=do-not-copy", HTTP_HOST="localhost:8781")
        login = urlsplit(detail.context["quote_login_url"])
        self.assertEqual(login.path, "/admin/login/")
        self.assertEqual(parse_qs(login.query), {"next": [path]})
        self.assertNotContains(detail, "do-not-copy")

    def test_only_owner_gets_quote_hook_in_both_local_profiles(self):
        self.assertContains(self.page("owner", User(is_active=True)), "当前账号不是管理员")
        self.page("owner", User(is_active=False, is_superuser=True))
        for profile in ("test", "local"):
            with self.settings(PROFILE=profile):
                for host in ("127.0.0.1:8780", "localhost:8781", "[::1]:8780"):
                    self.page("ready", self.admin, HTTP_HOST=host)

    def test_proxy_or_nonlocal_request_does_not_offer_login_or_reveal_configuration(self):
        for meta in ({"HTTP_HOST": "peer.test"}, {"REMOTE_ADDR": "192.0.2.1"},
                     {"HTTP_SEC_FETCH_SITE": "same-site"}, {"HTTP_SEC_FETCH_SITE": "cross-site"},
                     {"HTTP_FORWARDED": "for=example"}, {"HTTP_X_FORWARDED_PROTO": "https"}):
            with self.subTest(meta=meta):
                response = self.page("direct", self.admin, **meta)
                self.assertNotContains(response, "data-quote-login")
                self.assertNotContains(response, "Alpaca")
        for profile, https in (("peer-test", ""), ("peer-local", ""), ("local", "peer.test")):
            with self.subTest(profile=profile), self.settings(PROFILE=profile, HTTPS_HOST=https):
                response = self.page("profile", self.admin)
                self.assertNotContains(response, "data-quote-login")
                self.assertNotContains(response, "Alpaca")
