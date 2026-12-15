"""Import manually reviewed, hash-pinned local logo originals without networking."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management.base import BaseCommand, CommandError

from portal import finance_logo_store as store, finance_tradfi
from scripts.import_tradfi_logos import MAX_BYTES, MAX_MANIFEST_BYTES, official_entry, read_manifest, read_regular_file, verify_bytes


def validate(entries, catalog):
    for code, row in entries.items():
        try:
            official_entry(code, row, catalog, profile_local=True)
        except ValueError as error:
            raise ValueError(f"原图审批清单与此配置的标的身份不匹配：{error}") from None


def install(entries, source, root, catalog):
    validate(entries, catalog)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.is_junction():
        raise ValueError("本机原图目录不能是链接。")
    lock = root / ".logo-import.lock"
    try:
        with lock.open("xb"):
            pass
    except FileExistsError:
        raise ValueError("原图导入已锁定；请先确认没有其他原图导入正在运行。") from None
    try:
        return install_locked(entries, source, root, catalog)
    finally:
        lock.unlink()


def install_locked(entries, source, root, catalog):
    approved = root / "approved.json"
    try:
        previous = read_manifest(approved)
    except FileNotFoundError:
        previous = {}
    validate(previous, catalog)
    merged = {**previous, **entries}
    for code in entries.keys() & previous.keys():
        if entries[code] != previous[code]:
            raise ValueError(f"{code} 已有不同的原图审批，不会覆盖。")
    updated = (json.dumps(merged, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    if len(updated) > MAX_MANIFEST_BYTES:
        raise ValueError("合并后的审批清单超出大小上限。")

    with TemporaryDirectory(prefix=".logo-import-", dir=root) as work:
        work = Path(work)
        new_files = []
        for code, row in entries.items():
            name = row["file"]
            destination = root / name
            try:
                try:
                    content = read_regular_file(destination, MAX_BYTES)
                except FileNotFoundError:
                    content = read_regular_file(source / name, MAX_BYTES)
                    verify_bytes(row, content)
                    (work / name).write_bytes(content)
                    new_files.append(name)
                else:
                    verify_bytes(row, content)
            except (OSError, ValueError) as error:
                raise ValueError(f"{code} 的审核原图缺失、内容校验失败或与现有文件冲突；没有替换文件。") from error

        created = []
        try:
            for name in new_files:
                destination = root / name
                # Link within the same filesystem to create a full file without
                # ever replacing a pre-existing original, including on races.
                os.link(work / name, destination)
                created.append(destination)
            if merged != previous:
                (work / "approved.json").write_bytes(updated)
                os.replace(work / "approved.json", approved)
        except OSError:
            for path in created:
                path.unlink()
            raise
    return len(new_files), len(merged) - len(previous)


class Command(BaseCommand):
    help = "离线导入已核准原图及其清单；只写当前本机配置，不下载、不覆盖已批准原图。"

    def add_arguments(self, parser):
        parser.add_argument("--manifest", required=True, type=Path, help="经审核的 JSON 清单")
        parser.add_argument("--source-dir", required=True, type=Path, help="原始图像文件所在目录")

    def handle(self, *args, **options):
        if not store.local_profile():
            raise CommandError("原图仅限 local 或 test 本机配置，不能导入同步站。")
        try:
            entries = read_manifest(options["manifest"])
            if not entries:
                raise ValueError("审核清单为空。")
            files, logos = install(entries, options["source_dir"], store.approved_root(), finance_tradfi.INSTRUMENTS)
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"新登记 {logos} 个标的，写入 {files} 个原图文件；已有核准原图未被替换。")
