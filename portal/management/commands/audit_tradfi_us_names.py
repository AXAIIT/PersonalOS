"""Offline, read-only coverage of the active U.S. directory, not the historical registry."""
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from portal import finance_tradfi as tradfi, finance_us_labels
from portal.finance_us_names import HAN, is_us_security


GROUPS = {"stock": "美股股票", "etf": "美股 ETF"}


def audit():
    counts = {kind: dict(total=0, curated=0, translated=0, missing=0) for kind in GROUPS}
    missing = []
    local_labels = finance_us_labels.owner_labels()
    for symbol, entry in sorted(tradfi.visible_catalog().items()):
        if not is_us_security(entry):
            continue
        kind = tradfi.asset_type(entry)
        names = tradfi.instrument_names(symbol, entry, local_preview=True, local_labels=local_labels)
        row = counts[kind]
        row["total"] += 1
        label = names.get("chineseName", "").strip()
        # Count what the list actually shows. An English fallback or an empty
        # label must not make a missing name disappear from the report.
        if not HAN.search(label) or names.get("displayName") != label:
            row["missing"] += 1
            missing.append({
                "type": kind, "symbol": symbol, "displaySymbol": entry.get("displaySymbol", symbol),
                "venue": entry["venue"], "fullName": names["fullName"],
            })
        elif names.get("chineseNameType") == "译名":
            row["translated"] += 1
        else:
            row["curated"] += 1
    return {"usesLocalRoster": tradfi.US_ROSTER_CODES is not None, "summary": counts, "missing": missing}


class Command(BaseCommand):
    help = "离线统计当前美股股票、ETF 的中文名、参考译名和缺项；默认只输出统计。"

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, metavar="PATH", help="另存统计和缺名明细到新 JSON 文件，不覆盖已有文件")

    def handle(self, **options):
        if settings.PROFILE not in {"test", "local"} or settings.HTTPS_HOST:
            raise CommandError("仅限未设置公开 HTTPS 主机的本机 local/test 配置。")
        report = audit()
        if output := options["output"]:
            path = Path(output)
            if path.suffix.lower() != ".json" or path.name.lower().startswith("finance_"):
                raise CommandError("请使用单独的 .json 报告文件名，不得使用 finance_ 开头的输入文件名。")
            try:
                with path.open("x", encoding="utf-8") as stream:
                    json.dump(report, stream, ensure_ascii=False, indent=2)
                    stream.write("\n")
            except FileExistsError:
                raise CommandError("报告已存在，未覆盖。请更换文件名。") from None
            except OSError:
                raise CommandError("无法写入报告，请检查目标目录及权限。") from None
        self.stdout.write("核对范围：本机美股目录" if report["usesLocalRoster"] else "核对范围：内置目录（未加载本机美股名单）")
        for kind, name in GROUPS.items():
            row = report["summary"][kind]
            self.stdout.write(f"{name}：总数 {row['total']} · 收录中文名 {row['curated']} · "
                              f"参考译名 {row['translated']} · 缺失 {row['missing']}")
