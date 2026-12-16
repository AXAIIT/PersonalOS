"""The optional console prompt is confined to the new local server process."""

import ctypes as ct
import os
import warnings
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from . import finance_alpaca as alpaca
from . import finance_credential_store as vault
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
        self.load = self.enterContext(patch.object(vault, "load"))
        self.save = self.enterContext(patch.object(vault, "save"))
        self.available = self.enterContext(patch.object(vault, "enabled", return_value=True))

    def start(self, enabled=True, save=False):
        call_command("runlocal", alpaca=enabled, save_alpaca=save, no_browser=True,
                     stdout=self.output, stderr=self.output)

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
        self.save.assert_not_called()
        self.load.assert_not_called()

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

    def test_save_then_auto_load_both_profiles_without_prompt_or_environment(self):
        pair = ("example-id", "example-secret")
        self.prompt.side_effect = pair
        self.load.return_value = pair

        def check(*args, **kwargs):
            self.assertEqual(alpaca._credentials(), pair)
            self.assertNotIn("APCA_API_KEY_ID", os.environ)
            self.assertNotIn("APCA_API_SECRET_KEY", os.environ)
            raise CommandError("end of test")

        del os.environ["APCA_API_KEY_ID"], os.environ["APCA_API_SECRET_KEY"]
        with patch.object(runlocal, "call_command", side_effect=check):
            with self.assertRaisesMessage(CommandError, "end of test"):
                self.start(enabled=False, save=True)
            self.save.assert_called_once_with(pair)
            self.load.assert_not_called()
            self.prompt.reset_mock()
            for profile in ("test", "local"):
                with self.settings(PROFILE=profile, RELEASE="different-tag"), \
                        self.assertRaisesMessage(CommandError, "end of test"):
                    self.start(enabled=False)
                self.assertFalse(alpaca.configured())
            self.assertEqual(self.load.call_count, 2)
            self.prompt.assert_not_called()
        self.assertNotIn("example-", self.output.getvalue())

    def test_never_mix_env_and_saved_credentials_or_load_for_peers(self):
        command = runlocal.Command()
        self.assertIsNone(command.alpaca_credentials(False, False))
        del os.environ["APCA_API_SECRET_KEY"]
        self.assertIsNone(command.alpaca_credentials(False, False))
        del os.environ["APCA_API_KEY_ID"]
        for profile, host in (("peer-local", ""), ("peer-test", ""), ("local", "proxy.invalid")):
            with self.settings(PROFILE=profile, HTTPS_HOST=host):
                self.assertIsNone(command.alpaca_credentials(False, False))
                with self.assertRaises(CommandError):
                    self.start(enabled=False, save=True)
        self.load.assert_not_called()
        self.save.assert_not_called()
        self.prompt.assert_not_called()
        self.bind.assert_not_called()

    def test_store_failure_is_sanitized_and_ordinary_start_can_continue(self):
        del os.environ["APCA_API_KEY_ID"], os.environ["APCA_API_SECRET_KEY"]
        self.load.side_effect = OSError("private-vault-error")
        with patch.object(runlocal, "call_command", side_effect=CommandError("end of test")), \
                self.assertRaisesMessage(CommandError, "end of test"):
            self.start(enabled=False)
        self.assertIn("无法读取", self.output.getvalue())
        self.assertNotIn("private-", self.output.getvalue())
        self.prompt.side_effect = ["private-id", "private-secret"]
        self.save.side_effect = OSError("private-write-error")
        with self.assertRaisesMessage(CommandError, "无法保存") as ctx:
            self.start(enabled=False, save=True)
        self.assertNotIn("private-", str(ctx.exception) + self.output.getvalue())
        self.assertFalse(alpaca.configured())

    def test_disabled_vault_never_reads_writes_or_prompts(self):
        self.available.return_value = False
        del os.environ["APCA_API_KEY_ID"], os.environ["APCA_API_SECRET_KEY"]
        with self.assertRaisesMessage(CommandError, "Windows 凭据管理器"):
            self.start(enabled=False, save=True)
        self.assertIsNone(runlocal.Command().alpaca_credentials(False, False))
        self.load.assert_not_called()
        self.save.assert_not_called()
        self.prompt.assert_not_called()


class WindowsVaultTests(SimpleTestCase):
    def setUp(self):
        # Exercise the native pointer/length protocol without touching the user's Windows vault.
        self.api = self.enterContext(patch.object(vault, "_api")).return_value
        self.result = vault._Credential(Type=1, Persist=2)

        def read(target, kind, flags, address):
            self.assertEqual((target, kind, flags), ("PersonalOS:Alpaca", 1, 0))
            ct.cast(address, ct.POINTER(ct.POINTER(vault._Credential)))[0] = ct.pointer(self.result)
            return True

        self.api.CredReadW.side_effect = read

    def test_same_target_blob_roundtrip_and_release(self):
        def write(address, flags):
            entry = ct.cast(address, ct.POINTER(vault._Credential)).contents
            self.assertEqual((entry.TargetName, entry.UserName, entry.Type, entry.Persist, flags),
                             ("PersonalOS:Alpaca", "PersonalOS", 1, 2, 0))
            self.payload = ct.create_string_buffer(ct.string_at(entry.CredentialBlob, entry.CredentialBlobSize))
            self.result.CredentialBlob = ct.addressof(self.payload)
            self.result.CredentialBlobSize = entry.CredentialBlobSize
            return True

        self.api.CredWriteW.side_effect = write
        for pair in (("first-id", "first-secret"), ("next-id", "next-secret")):
            vault.save(pair)
            self.assertEqual(vault.load(), pair)
        self.assertEqual(self.api.CredFree.call_count, 2)
        self.result.CredentialBlobSize = 1
        with self.assertRaises(ValueError):
            vault.load()
        self.assertEqual(self.api.CredFree.call_count, 3)

    def test_missing_disallowed_and_invalid(self):
        self.api.CredReadW.side_effect = None
        self.api.CredReadW.return_value = False
        with patch.object(ct, "get_last_error", side_effect=[1168, 5], create=True):
            self.assertIsNone(vault.load())
            with self.assertRaises(OSError):
                vault.load()
        self.api.CredFree.assert_not_called()
        for pair in (("id", ""), ("id\nbad", "secret"), ("id", "a" * 2560)):
            with self.assertRaises(ValueError):
                vault.save(pair)
        self.api.CredWriteW.assert_not_called()
