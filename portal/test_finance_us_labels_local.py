"""Personal supplements are atomic local files, never a source of tradability."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase

from . import finance_tradfi as tradfi, finance_us_labels as labels


def entry(full):
    return {"name": full, "venue": "NASDAQ", "group": "美股", "currency": "USD", "timezone": "America/New_York"}


def label(name, full="Sample Inc.", kind="中文名"):
    return ["EXAMPLE", "NASDAQ", "美股", full, name, kind, "https://example.org/name"]


class LocalLabelTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.root / "data"
        self.file = self.directory / labels.LABEL_FILE
        self.seed = self.root / "release.json"
        self.enterContext(patch.object(labels, "SEED_FILE", self.seed))
        self.enterContext(self.settings(PROFILE="local", HTTPS_HOST="", TRADFI_PROJECT_DATA=self.directory))
        self.write(self.seed, label("版本名称"))
        self.stock = entry("Sample Inc.")

    @staticmethod
    def write(path, *rows):
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8-sig")

    def name(self, local=True):
        row = tradfi.instrument_names("EXAMPLE", self.stock, local_preview=local)
        return row["displayName"], row.get("chineseNameSource")

    def test_create_once_for_both_profiles_without_changing_user_data(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: labels.initialize_owner_labels(), range(8)))
        self.assertEqual(list(self.directory.iterdir()), [self.file])
        self.assertEqual(self.file.read_bytes(), self.seed.read_bytes())
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.write(self.file, label("我的名称"))
        previous = self.file.read_bytes()
        with self.settings(PROFILE="test"):
            labels.initialize_owner_labels()
            self.assertEqual(self.name(), ("我的名称", "本机补录"))
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertEqual(self.name(False), ("", None))

    def test_reload_replacement_removal_invalid_and_changed_identity(self):
        self.directory.mkdir()
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.write(self.file, label("甲公司"))
        self.assertEqual(self.name(), ("甲公司", "本机补录"))
        alternate = self.directory / "replacement.json"
        self.write(alternate, label("乙公司"))
        alternate.replace(self.file)
        self.assertEqual(self.name(), ("乙公司", "本机补录"))
        self.write(self.file, label("错误主体", full="Previous Inc."))
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.write(self.file, label("参考音译", kind="译名"))
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.file.write_bytes(b"[{")
        labels.initialize_owner_labels()
        self.assertEqual(self.file.read_bytes(), b"[{")
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.file.unlink()
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.seed.unlink()
        self.assertEqual(self.name(), ("", None))

    def test_no_seed_or_personal_io_on_public_or_sync_profiles(self):
        for options in ({"PROFILE": "peer-test"}, {"PROFILE": "peer-local"}, {"HTTPS_HOST": "host.example"}):
            with self.settings(**options), patch.object(labels, "_read", side_effect=AssertionError):
                labels.initialize_owner_labels()
                self.assertEqual(self.name(), ("", None))
                self.assertFalse(self.directory.exists())

    def test_seed_write_failure_does_not_block_fallback_or_leave_temporary_files(self):
        with patch.object(labels.os, "link", side_effect=PermissionError):
            self.assertIs(labels.initialize_owner_labels(), False)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.seed.write_bytes(b"invalid")
        labels.initialize_owner_labels()
        self.assertFalse(self.file.exists())

    def test_local_and_seed_symlinks_are_not_followed_or_written_through(self):
        other = self.root / "other"
        other.mkdir()
        try:
            self.directory.symlink_to(other, target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest("Cannot create symlinks on this host")
        labels.initialize_owner_labels()
        self.assertEqual(list(other.iterdir()), [])
        self.directory.unlink()
        self.directory.mkdir()
        target = other / "do-not-change"
        self.write(target, label("链接文件"))
        self.file.symlink_to(target)
        labels.initialize_owner_labels()
        self.assertTrue(self.file.is_symlink())
        self.assertEqual(self.name(), ("版本名称", "版本补录"))
        self.file.unlink()
        self.seed.unlink()
        self.seed.symlink_to(target)
        labels.initialize_owner_labels()
        self.assertFalse(self.file.exists())
        self.assertEqual(self.name(), ("", None))

    def test_directory_reads_once_per_catalog_and_never_admits_a_new_instrument(self):
        rows = {"EXAMPLE": self.stock, "SAMPLE": entry("Other Inc.")}
        with (patch.object(tradfi, "visible_catalog", return_value=rows),
              patch.object(tradfi, "INSTRUMENTS", rows),
              patch.object(tradfi, "preview_series", return_value={}),
              patch.object(labels, "owner_labels", wraps=labels.owner_labels) as snapshot):
            public = tradfi.market_data()["catalog"]["data"]
            self.assertFalse(public["EXAMPLE"]["displayName"])
            snapshot.assert_not_called()
            local = tradfi.market_data(local_preview=True)["catalog"]["data"]
            snapshot.assert_called_once_with()
            self.assertEqual(set(local), set(rows))
            self.assertEqual(local["EXAMPLE"]["displayName"], "版本名称")
            self.assertFalse(local["SAMPLE"]["displayName"])

    def test_direct_guest_gets_release_names_without_opening_personal_file(self):
        self.directory.mkdir()
        self.write(self.file, label("私人名称"))
        rows = {"EXAMPLE": self.stock}
        with (patch.object(tradfi, "visible_catalog", return_value=rows),
              patch.object(tradfi, "INSTRUMENTS", rows),
              patch.object(tradfi, "preview_series", return_value={}),
              patch.object(labels, "owner_labels", side_effect=AssertionError),
              patch.object(labels, "load_labels", wraps=labels.load_labels) as read):
            market = tradfi.market_data(release_preview=True)["catalog"]["data"]
            self.assertEqual(market["EXAMPLE"]["displayName"], "版本名称")
            read.assert_called_once_with(self.seed)
            chart = tradfi.chart_data("EXAMPLE", "1d", release_preview=True)
            self.assertEqual(chart["pair"]["displayName"], "版本名称")
            self.assertNotIn("私人名称", str(chart))
            with self.settings(PROFILE="peer-test"):
                read.reset_mock()
                chart = tradfi.chart_data("EXAMPLE", "1d", release_preview=True)
                self.assertEqual(chart["pair"]["displayName"], "")
                read.assert_not_called()

    def test_cli_redirects_both_roots_before_loading_settings(self):
        self.directory.mkdir()
        self.write(self.file, label("真实目录的别名"))
        original = self.file.read_bytes()
        runtime = self.root / "runtime"
        keys = ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "ALPACA_HK_LIVE",
                "TWELVE_DATA_API_KEY", "KOREA_DATA_SERVICE_KEY", "KOREA_ETF_DATA_SERVICE_KEY")
        self.enterContext(patch.dict(os.environ, dict.fromkeys(keys, "not-a-live-credential"),
                                     PERSONALOS_PROFILE="local", PERSONALOS_CHECKOUT_ROOT=str(self.root),
                                     PERSONALOS_DATA_ROOT=str(runtime)))
        self.enterContext(patch.object(sys, "argv", ["manage.py", "test", "portal"]))
        captured = []

        def inspect_settings(argv):
            # Load real settings at the CLI boundary, before discovery or TestCase overrides.
            self.assertTrue(all(key not in os.environ for key in keys))
            cfg = runpy.run_path(str(settings.BASE_DIR / "personalos" / "settings.py"))
            self.assertFalse(cfg["DATA_ROOT"].is_relative_to(runtime))
            self.assertNotEqual(cfg["TRADFI_PROJECT_DATA"], self.directory)
            with self.settings(**{k: cfg[k] for k in ("DATA_ROOT", "TRADFI_PROJECT_DATA", "PROFILE", "HTTPS_HOST")}):
                self.assertEqual(labels.owner_labels()[0], {})
                labels.initialize_owner_labels()
                self.assertEqual((settings.TRADFI_PROJECT_DATA / labels.LABEL_FILE).read_bytes(), self.seed.read_bytes())
                captured.extend((settings.TRADFI_PROJECT_DATA, settings.DATA_ROOT))

        with patch("django.core.management.execute_from_command_line", side_effect=inspect_settings) as dispatch:
            runpy.run_path(str(settings.BASE_DIR / "manage.py"), run_name="__main__")
        dispatch.assert_called_once()
        self.assertTrue(all(not path.exists() for path in captured))
        self.assertFalse(runtime.exists())
        self.assertEqual(self.file.read_bytes(), original)

    def test_equal_length_owner_edit_with_unchanged_timestamps(self):
        self.directory.mkdir()
        self.write(self.file, label("版本名称"))
        # Keep reads and writes real, but emulate a filesystem with coarse timestamps.
        before = self.file.stat()
        with patch.object(Path, "lstat", return_value=before), patch.object(os, "fstat", return_value=before):
            self.assertEqual(labels.load_labels(self.file)["EXAMPLE"].chinese, "版本名称")
            self.write(self.file, label("我的名称"))
            self.assertEqual(labels.load_labels(self.file)["EXAMPLE"].chinese, "我的名称")

    def test_windows_creation_time_can_differ_from_handle_change_time(self):
        self.directory.mkdir()
        self.write(self.file, label("我的名称"))
        info = self.file.stat()
        handle = SimpleNamespace(**{key: getattr(info, key) for key in (
            "st_mode", "st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")})
        handle.st_ctime_ns += 100
        with patch.object(os, "fstat", return_value=handle):
            self.assertEqual(labels.load_labels(self.file)["EXAMPLE"].chinese, "我的名称")
            handle.st_ino += 1
            self.assertEqual(labels.load_labels(self.file), {})
        handle.st_ino = info.st_ino
        with patch.object(os, "fstat", side_effect=(info, handle)):
            self.assertEqual(labels.load_labels(self.file), {})
