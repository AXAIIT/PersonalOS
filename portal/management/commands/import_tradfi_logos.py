"""Import manually reviewed, hash-pinned local logo originals without networking."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management.base import BaseCommand, CommandError

from portal import finance_logo_store as store, finance_tradfi
from scripts.import_tradfi_logos import MAX_BYTES, MAX_MANIFEST_BYTES, REVIEWED_LOCAL, download, download_figma, official_entry, read_manifest, read_regular_file, verify_bytes


def validate(entries, catalog):
    for code, row in entries.items():
        try:
            official_entry(code, row, catalog, profile_local=True)
        except ValueError as error:
            raise ValueError(f"图片审批清单与此配置的标的身份不匹配：{error}") from None


def install(entries, source, root, catalog):
    validate(entries, catalog)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.is_junction():
        raise ValueError("本机图片目录不能是链接。")
    lock = root / ".logo-import.lock"
    try:
        with lock.open("xb"):
            pass
    except FileExistsError:
        raise ValueError("图片导入已锁定；请先确认没有其他图片导入正在运行。") from None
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
    # Old approvals for a delisted code stay on disk without blocking new imports.
    validate({code: row for code, row in previous.items() if code in catalog}, catalog)
    merged = {**previous, **entries}
    for code in entries.keys() & previous.keys():
        if entries[code] != previous[code]:
            raise ValueError(f"{code} 已有不同的图片审批，不会覆盖。")
    matched = {}
    for code, row in merged.items():
        if code in catalog:
            matched.setdefault(row["sha256"], set()).add(code)
    for code, row in entries.items():
        if len(matched[row["sha256"]]) > 1:
            raise ValueError(f"{code} 与其他标的图片字节相同，不会把共用图登记为多个标的图片。")
    updated = (json.dumps(merged, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n").encode()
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
                raise ValueError(f"{code} 的审核图片缺失、内容校验失败或与现有文件冲突；没有替换文件。") from error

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
    help = "导入已核准图片；默认离线。使用 --reviewed 从发行方下载固定版本，不覆盖已有文件。"

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--manifest", type=Path, help="经审核的 JSON 清单（离线）")
        mode.add_argument("--reviewed", action="store_true", help="仅从发行方下载本版本核实的固定原图")
        parser.add_argument("--source-dir", type=Path, help="离线模式的原始图像目录")
        parser.add_argument("--symbol", nargs="+", choices=sorted(REVIEWED_LOCAL), help="只更新选定的已核实原图")

    def handle(self, *args, **options):
        if not store.local_profile():
            raise CommandError("图片仅限 local 或 test 本机配置，不能导入同步站。")
        if options["reviewed"]:
            if options["source_dir"]:
                raise CommandError("--reviewed 不与 --source-dir 同用。")
            self.install_reviewed(options["symbol"] or tuple(REVIEWED_LOCAL))
            return
        if not options["source_dir"] or options["symbol"]:
            raise CommandError("离线模式需要 --manifest 和 --source-dir；不要使用 --symbol。")
        try:
            entries = read_manifest(options["manifest"])
            if not entries:
                raise ValueError("审核清单为空。")
            files, logos = install(entries, options["source_dir"], store.approved_root(), finance_tradfi.INSTRUMENTS)
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"新登记 {logos} 个标的，写入 {files} 个本地图片文件；已有核准图片未被替换。")

    def install_reviewed(self, symbols):
        catalog = finance_tradfi.visible_catalog()
        installed = 0
        failed = []
        with TemporaryDirectory(prefix="personalos-reviewed-logo-") as work:
            for code in dict.fromkeys(symbols):
                row = REVIEWED_LOCAL[code]
                try:
                    official_entry(code, row, catalog, profile_local=True)
                    if store.image_data(code, catalog) is not None:
                        self.stdout.write(f"{code}：已有核准原图，保留。")
                        installed += 1
                        continue
                    image = download_figma() if code == "FIG" else download(row["sourceUrl"])
                    verify_bytes(row, image)
                    (Path(work) / row["file"]).write_bytes(image)
                    install({code: row}, Path(work), store.approved_root(), finance_tradfi.INSTRUMENTS)
                    self.stdout.write(f"{code}：已从发行方安装并校验原图。")
                    installed += 1
                except (OSError, ValueError):
                    self.stderr.write(f"{code}：未安装。检查目录、官网可达性或原图校验；原档未被覆盖。")
                    failed.append(code)
        self.stdout.write(f"已就绪 {installed} 个已核实标的；未安装 {len(failed)} 个。")
        if failed:
            raise CommandError("以下原图仍缺失或未更新：" + "、".join(failed))
