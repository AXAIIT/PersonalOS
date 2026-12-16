"""The optional console prompt is confined to the new local server process."""

import os
import warnings
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from . import finance_alpaca as alpaca
from .management.commands import runlocal


@override_settings(PROFILE="local", HTTPS_HOST="")
class AlpacaStartupTests(SimpleTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, APCA_API_KEY_ID="env-id", APCA_API_SECRET_KEY="env-secret"))
        self.tty = self.enterContext(patch.object(runlocal.sys, "stdin"))
        self.tty.isatty.return_value = True
        self.prompt = self.enterContext(patch.object(runlocal.getpass, "getpass"))
        opener = self.enterContext(patch.object(runlocal, "build_opener"))
        opener.return_value.open.side_effect = OSError
        self.bind = self.enterContext(patch.object(runlocal, "create_server"))
        self.output = StringIO()

    def start(self, enabled=True):
        call_command("runlocal", alpaca=enabled, no_browser=True, stdout=self.output)

    def test_override_lasts_only_for_server_and_is_not_inherited(self):
        self.prompt.side_effect = ["one-time-id", "one-time-secret"]

        def check(*args, **kwargs):
            self.assertEqual(alpaca._credentials(), ("one-time-id", "one-time-secret"))
            self.assertEqual(os.getenv("APCA_API_KEY_ID"), "env-id")
            self.assertEqual(os.getenv("APCA_API_SECRET_KEY"), "env-secret")
            raise CommandError("stop before migrations")

        with patch.object(runlocal, "call_command", side_effect=check), self.assertRaisesMessage(
                CommandError, "stop before migrations"):
            self.start()
        self.assertEqual(alpaca._credentials(), ("env-id", "env-secret"))
        self.assertNotIn("one-time", self.output.getvalue())
        self.bind.return_value.close.assert_called_once()

    def test_default_does_not_prompt(self):
        with patch.object(runlocal, "call_command", side_effect=CommandError("stop before migrations")), \
                self.assertRaisesMessage(CommandError, "stop before migrations"):
            self.start(enabled=False)
        self.prompt.assert_not_called()

    def test_rejects_peers_https_and_occupied_ports_before_prompt(self):
        for profile, host in (("peer-local", ""), ("peer-test", ""), ("local", "example.invalid")):
            with self.settings(PROFILE=profile, HTTPS_HOST=host), self.assertRaises(CommandError):
                self.start()
        self.bind.assert_not_called()
        self.bind.side_effect = OSError
        with self.assertRaisesMessage(CommandError, "已被占用"):
            self.start()
        self.prompt.assert_not_called()

    def test_refuses_non_interactive_echoing_or_incomplete_input(self):
        self.tty.isatty.return_value = False
        with self.assertRaisesMessage(CommandError, "交互终端"):
            self.start()
        self.prompt.assert_not_called()
        self.tty.isatty.return_value = True
        self.prompt.side_effect = lambda prompt: warnings.warn("echo", runlocal.getpass.GetPassWarning)
        with self.assertRaisesMessage(CommandError, "无法安全读取"):
            self.start()
        self.prompt.side_effect = ["one-time-id", " "]
        with self.assertRaisesMessage(CommandError, "不能为空"):
            self.start()
        self.assertEqual(alpaca._credentials(), ("env-id", "env-secret"))
