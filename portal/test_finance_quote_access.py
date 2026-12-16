from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, User
from django.test import RequestFactory, SimpleTestCase

from . import finance, finance_alpaca, finance_intraday, finance_latest, finance_tradfi as tradfi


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
        self.assertEqual(finance.local_finance_preview(request),
                         state == "ready" and finance.is_owner(request.user))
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

    def test_board_and_bookmarks_get_local_quotes_without_admin_private_access(self):
        for profile in ("test", "local"):
            with self.settings(PROFILE=profile):
                for host in ("127.0.0.1:8780", "localhost:8781", "[::1]:8780"):
                    for user in (AnonymousUser(), User(is_active=True), self.admin):
                        with self.subTest(profile=profile, host=host, user=user):
                            page = self.page("ready", user, HTTP_HOST=host)
                            self.assertEqual(b"data-local-alpaca-only" in page.content, user != self.admin)
                            self.assertNotContains(page, "data-quote-login")
        response = self.client.get("/finance/market/tradfi/NVDA/", HTTP_HOST="localhost:8781")
        self.assertContains(response, "data-live-quote")
        self.assertNotContains(response, "data-quote-login")
        self.credentials.assert_not_called()

    browser = {"HTTP_HOST": "127.0.0.1:8780", "HTTP_X_REQUESTED_WITH": "XMLHttpRequest",
               "HTTP_SEC_FETCH_SITE": "same-origin"}
    url = "/finance/api/v1/market/tradfi/NVDA/"

    def test_guest_intraday_and_chart_periods_are_market_data_only(self):
        self.credentials.return_value = ("sample", "private")
        fake = {"state": "ok", "data": [[100, 1, 2, 1, 2, 100]]}
        with patch.object(finance_intraday, "eligible", return_value=True), patch.object(
                finance_intraday, "latest", return_value=fake) as bars, patch.object(
                tradfi.finance_us_labels, "owner_labels") as labels, patch.object(
                finance_latest, "provider_snapshot") as owner:
            for profile in ("local", "test"):
                with self.settings(PROFILE=profile):
                    chart = self.client.get(self.url, {"part": "chart"}, **self.browser)
                    self.assertEqual(set(chart.json()["pair"]["intradayPeriods"]), tradfi.INTRADAY_PERIODS)
                    for interval in tradfi.INTRADAY_PERIODS:
                        response = self.client.get(self.url, {"part": "latest", "interval": interval}, **self.browser)
                        self.assertEqual(response["Cache-Control"], "private, no-store")
                        self.assertEqual(response.json(), fake)
                        bars.assert_called_with("NVDA", interval)
            with patch.object(finance, "is_owner", return_value=True):
                self.assertEqual(self.client.get(self.url, {"part": "latest", "interval": "1m"},
                                                 **self.browser).json(), fake)
            self.credentials.return_value = ("", "")
            self.assertNotIn("intradayPeriods", self.client.get(self.url, **self.browser).json()["pair"])
            labels.assert_not_called()
            owner.assert_not_called()

    def test_guest_us_daily_never_requests_other_entitlements_or_personal_supplements(self):
        with patch.object(tradfi, "visible_catalog", return_value={"NVDA": tradfi.INSTRUMENTS["NVDA"]}), patch.object(
                finance_alpaca, "snapshot", return_value={"state": "restricted"}) as alpaca, patch.object(
                finance_latest, "provider_snapshot") as owner, patch.object(
                tradfi, "original_preview_series") as private:
            response = self.client.get(self.url, {"part": "latest"}, **self.browser)
            self.assertEqual(response.json(), {"state": "restricted", "source": "Alpaca"})
            for code in ("0700", "009150", "TSLA"):
                response = self.client.get(self.url.replace("NVDA", code), {"part": "latest"}, **self.browser)
                self.assertEqual(response.json()["state"], "unsupported")
            alpaca.assert_called_once()
            owner.assert_not_called()
            private.assert_not_called()

    def test_browser_header_does_not_override_network_profile_method_or_origin(self):
        with patch.object(finance_intraday, "latest") as bars, patch.object(finance_alpaca, "snapshot") as daily:
            for meta in ({"REMOTE_ADDR": "192.0.2.1"}, {"HTTP_HOST": "peer.test"},
                         {"HTTP_X_REQUESTED_WITH": ""}, {"HTTP_SEC_FETCH_SITE": "cross-site"},
                         {"HTTP_SEC_FETCH_SITE": "same-site"}, {"HTTP_SEC_FETCH_SITE": "none"},
                         {"HTTP_ORIGIN": "http://127.0.0.1:8781"}, {"HTTP_ORIGIN": "null"},
                         {"HTTP_X_REAL_IP": "127.0.0.1"}, {"HTTP_X_FORWARDED_FOR": "127.0.0.1"},
                         {"HTTP_FORWARDED": "for=example"}):
                with self.subTest(meta=meta):
                    self.assert_no_quotes(self.browser | meta)
            for profile in ("peer-test", "peer-local"):
                with self.settings(PROFILE=profile):
                    self.assert_no_quotes(self.browser)
            with self.settings(HTTPS_HOST="peer.test"):
                self.assert_no_quotes(self.browser)
            self.assertEqual(self.client.head(self.url + "?part=latest", **self.browser).status_code, 404)
            self.credentials.assert_not_called()
            bars.assert_not_called()
            daily.assert_not_called()

    def assert_no_quotes(self, meta):
        quotes = self.client.get("/finance/api/v1/markets/?market=tradfi&quotes=NVDA", **meta)
        self.assertEqual(quotes.status_code, 404)
        self.assertNotIn("intradayPeriods", self.client.get(self.url, **meta).json()["pair"])
        for interval in ("1d", "1m"):
            self.assertNotEqual(self.client.get(self.url, {"part": "latest", "interval": interval},
                                                **meta).json()["state"], "ok")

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
