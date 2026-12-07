from collections import Counter
from pathlib import Path
from zipfile import BadZipFile

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from portal.papernotes_guides import import_guides


class Command(BaseCommand):
    help = "从 PaperNotes 的署名许可源码 ZIP 和可选网页快照补齐已发布论文的阅读解读。"

    def add_arguments(self, parser):
        parser.add_argument("snapshot", type=Path, help="GitHub 固定提交的 Paper-Notes ZIP")
        parser.add_argument("--html-cache", type=Path, help="中文站详情页快照，文件名为其 URL 的 SHA-256 加 .html")
        parser.add_argument("--year", type=int, default=2026)
        parser.add_argument("--apply", action="store_true", help="写入本站的外部解读库")

    def handle(self, *args, **options):
        def progress(current, total):
            if options["verbosity"]:
                self.stdout.write(f"已核对 {current}/{total} 条书目", ending="\n")
                self.stdout.flush()

        try:
            revision, editions = import_guides(options["snapshot"], options["html_cache"], options["year"],
                                               apply=options["apply"], progress=progress)
        except (OSError, ValueError, KeyError, BadZipFile) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"{settings.PROFILE} · {revision} · {'写入' if options['apply'] else '试算'}")
        total = Counter()
        for edition, count in sorted(editions.items()):
            total.update(count)
            self.stdout.write(f"{edition}  源码 {count['archive']} · 网页 {count['hosted']} · 已有 {count['unchanged']} · 未匹配 {count['unmatched']}")
        self.stdout.write(f"合计  源码 {total['archive']} · 网页 {total['hosted']} · 已有 {total['unchanged']} · 未匹配 {total['unmatched']}")
