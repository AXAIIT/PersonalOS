from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from portal.papernotes import import_catalogue, load_catalogue


class Command(BaseCommand):
    help = "从本地 PaperNotes 索引快照导入书目。默认只试算。"

    def add_arguments(self, parser):
        parser.add_argument("snapshot", type=Path)
        parser.add_argument("--year", type=int, default=2026)
        parser.add_argument("--apply", action="store_true", help="确认写入数据")
        parser.add_argument("--drafts", action="store_true", help="以待同步草稿导入")

    def handle(self, *args, **options):
        apply, drafts = options["apply"], options["drafts"]
        if apply and (settings.DATA_ROOT / "sync.json").exists() and not drafts:
            raise CommandError("已配对的客户端请使用 --drafts，并在目标站确认公开。")
        if drafts and settings.PROFILE.startswith("peer-"):
            raise CommandError("同步站不生成客户端待发送队列。")
        try:
            items, paths = load_catalogue(options["snapshot"], options["year"])
            inserted = import_catalogue(items, apply=apply, drafts=drafts)
        except (OSError, ValueError, KeyError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        unique = Counter(item["venue"] for item in items)
        self.stdout.write(f"环境 {settings.PROFILE}，条目 {sum(paths.values())}，归并后 {len(items)}，"
                          f"{'新增' if apply else '可新增'} {sum(inserted.values())}")
        for venue in sorted(paths):
            self.stdout.write(f"{venue} {paths[venue]} → {unique[venue]}，"
                              f"{'新增' if apply else '可新增'} {inserted[venue]}")
