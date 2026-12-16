"""Personal supplements are atomic local files, never a source of tradability."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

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
