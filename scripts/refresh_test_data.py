"""Refresh the local test profile from a consistent snapshot of the local deployment."""

import os
import shutil
import socket
import sqlite3
from contextlib import closing
from datetime import datetime
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory


def require_test_offline():
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", 8781)) == 0:
            raise SystemExit("请先停止 8781 测试版，再刷新数据。")


def copy_snapshot(source, stage):
    database = source / "personalos.sqlite3"
    if not database.is_file():
        raise SystemExit("找不到本地正式版的 SQLite 数据库。")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as original, closing(
            sqlite3.connect(stage / database.name)) as cloned:
        original.backup(cloned)
        counts = cloned.execute("SELECT kind, count(*) FROM portal_record GROUP BY kind ORDER BY kind").fetchall()
        with cloned:
            for table in ("django_session", "portal_operation", "portal_receipt", "portal_syncstate"):
                cloned.execute(f"DELETE FROM {table}")
            cloned.execute("UPDATE portal_record SET remote_version = 0 WHERE remote_version != 0")
        if cloned.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise SystemExit("测试副本未通过 SQLite 完整性检查。")
        media = source / "private-files"
        if media.is_dir():
            shutil.copytree(media, stage / media.name)
        assets = cloned.execute("SELECT DISTINCT digest FROM portal_asset").fetchall()
        for (digest,) in assets:
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                raise SystemExit("附件摘要格式无效。")
            blob = stage / "private-files" / digest[:2] / digest
            if not blob.is_file():
                raise SystemExit(f"测试副本缺少附件 {digest}。")
            with blob.open("rb") as content:
                if file_digest(content, "sha256").hexdigest() != digest:
                    raise SystemExit(f"测试副本的附件 {digest} 校验失败。")
    for flag in ("demo-initialized", "paper-demo-initialized"):
        (stage / flag).touch()
    return counts, len(assets)


def main():
    data = (Path(os.environ["LOCALAPPDATA"]) / "PersonalOS" / "data").resolve()
    source, target = data / "local", data / "test"
    if source.resolve() != source or target.resolve() != target:
        raise SystemExit("正式版和测试版必须使用各自的默认数据目录。")
    require_test_offline()
    with TemporaryDirectory(prefix="personalos-test-refresh-", dir=data) as temporary:
        stage = Path(temporary) / "test"
        stage.mkdir()
        counts, assets = copy_snapshot(source, stage)
        require_test_offline()
        backup = data.parent / "backups" / ("test-before-refresh-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        target.mkdir(exist_ok=True)
        backup.mkdir(parents=True)
        replace_test_files(stage, target, backup)
    print("测试副本记录数", dict(counts), "已校验附件", assets)
    print("原测试数据备份", backup)


def replace_test_files(stage, target, backup):
    # Keep the static file cache, which is rebuilt from the checkout on startup.
    names = ("personalos.sqlite3", "personalos.sqlite3-wal", "personalos.sqlite3-shm", "personalos.sqlite3-journal",
             "demo-initialized", "paper-demo-initialized",
             "sync.json", "sync.key", "secret.key", "首次登录.txt")
    previous = [target / name for name in names if (target / name).is_file()]
    previous.extend(path for path in (target / "private-files").rglob("*") if path.is_file())
    incoming = [path for path in stage.rglob("*") if path.is_file()]
    saved, installed = [], []
    try:
        for path in previous:
            relative = path.relative_to(target)
            (backup / relative).parent.mkdir(parents=True, exist_ok=True)
            path.rename(backup / relative)
            saved.append(relative)
        for path in incoming:
            relative = path.relative_to(stage)
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            path.rename(target / relative)
            installed.append(relative)
    except OSError:
        for name in reversed(installed):
            (target / name).rename(stage / name)
        for name in reversed(saved):
            (backup / name).rename(target / name)
        raise


if __name__ == "__main__":
    main()
