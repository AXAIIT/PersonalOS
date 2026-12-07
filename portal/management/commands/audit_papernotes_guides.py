from collections import Counter
import json

from django.core.management.base import BaseCommand
from django.db import connection

from portal.models import PaperNotesGuide
from portal.papernotes_guides import guide_targets, valid_guide_sections


class Command(BaseCommand):
    help = "从实际数据库核对 PaperNotes 解读覆盖率、结构和可选的 SQLite 完整性。"

    def add_arguments(self, parser):
        parser.add_argument("--year", type=int, default=2026)
        parser.add_argument("--integrity", action="store_true")

    def handle(self, *args, **options):
        targets = guide_targets(options["year"])
        status = {url: "missing" for url in targets}
        sections_total = 0
        for url, sections in PaperNotesGuide.objects.values_list("source_url", "sections").iterator():
            if url not in targets:
                continue
            if valid_guide_sections(sections):
                status[url] = "valid"
                sections_total += len(sections)
            else:
                status[url] = "invalid"
        counts = Counter(status.values())
        remaining = [url for url, value in status.items() if value != "valid"]
        result = {"year": options["year"], "targets": len(targets), "valid": counts["valid"],
                  "sections": sections_total, "missing": counts["missing"], "invalid": counts["invalid"],
                  "remaining_by_edition": dict(Counter(url.split("/")[3] for url in remaining)),
                  "invalid_urls": [url for url, value in status.items() if value == "invalid"],
                  "complete": bool(targets) and not remaining}
        if options["integrity"]:
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA integrity_check")
                result["sqlite_integrity"] = [row[0] for row in cursor.fetchall()]
            result["complete"] &= result["sqlite_integrity"] == ["ok"]
        return json.dumps(result, ensure_ascii=False)
