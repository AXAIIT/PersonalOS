"""Read-only audit of approved originals in the active US/HK directory."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from unicodedata import category

from django.core.management.base import BaseCommand, CommandError

from portal import finance, finance_logo_store, finance_tradfi as tradfi
from scripts import import_tradfi_logos as logos


GROUPS = ("us", "stock"), ("us", "etf"), ("hk", "stock"), ("hk", "etf")
BUILTIN_ROOT = logos.ROOT / "portal" / "static" / "portal" / "asset-logos"
COLUMN_NAMES = "region", "type", "symbol", "display_symbol", "name", "status", "reason"


@dataclass
class Result:
    region: str
    security: str
    symbol: str
    display: str
    name: str
    status: str = "missing"
    reason: str = "no_approved_entry"
    sha: str = ""


def manifest(path):
    try:
        return logos.read_manifest(path)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise CommandError(f"无法审计：{path.name} 不是可读取的有效原图清单。未改动文件。") from None


def check(result, asset_dir, entry, *, profile_local, catalog):
    # Validate before using any path or source text from the manifest. The
    # source and rights URLs are evidence only; this command never opens them.
    try:
        logos.official_entry(result.symbol, entry, catalog, profile_local=profile_local)
    except (OSError, ValueError, KeyError, TypeError):
        result.status, result.reason = "invalid", "approval_or_identity_invalid"
        return
    try:
        image = logos.read_regular_file(asset_dir / entry["file"], logos.MAX_BYTES)
    except FileNotFoundError:
        result.reason = "approved_file_missing"
        return
    except (OSError, ValueError):
        result.status, result.reason = "invalid", "unreadable_or_unsafe_file"
        return
    try:
        logos.verify_bytes(entry, image)
    except (OSError, ValueError):
        result.status, result.reason = "invalid", "checksum_or_format_invalid"
        return
    result.status, result.reason, result.sha = "verified", "", entry["sha256"]


def audit(profile_root, local, packaged):
    rows, used = [], defaultdict(list)
    # visible_catalog matches discovery including any opt-in profile snapshot;
    # old bookmarks, arbitrary archive entries, REITs and unclassified rows
    # are not part of any of these four stock/ETF denominators.
    for symbol, item in sorted(tradfi.visible_catalog().items()):
        region = finance.tradfi_directory_region(item)
        security = tradfi.asset_type(item)
        if (region, security) not in GROUPS:
            continue
        result = Result(region, security, symbol, item.get("displaySymbol", symbol), item["name"])
        if symbol in local:
            check(result, profile_root, local[symbol], profile_local=True, catalog={symbol: item})
        elif symbol in packaged and symbol in finance.TRADFI_OFFICIAL_LOGOS:
            check(result, BUILTIN_ROOT, packaged[symbol], profile_local=False, catalog={symbol: item})
        if result.status == "verified":
            used[result.sha].append(result)
        rows.append(result)
    for group in used.values():
        if len(group) > 1:
            # Equal bytes may be legitimate for listings of the same issuer,
            # but no reviewed exception is registered. Never count equal
            # bytes across ETF/stock, or across any unreviewed pair, as verified.
            for row in group:
                row.status, row.reason = "duplicate", "duplicate_sha256"
    return rows


def tsv_cell(value):
    cell = "".join(" " if category(char).startswith("C") or char in {"\u2028", "\u2029"} else char for char in value)
    if cell.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + cell
    return cell


class Command(BaseCommand):
    help = "只读审核本机传统金融美股／港股股票和 ETF 的已批准图片覆盖，不联网，也不修改文件。"

    def add_arguments(self, parser):
        parser.add_argument("--format", choices=("text", "tsv"), default="text", help="tsv 只输出待补、无效及重复明细")

    def handle(self, **opts):
        if not finance_logo_store.local_profile():
            raise CommandError("仅限未设置公开 HTTPS 主机的本机 local/test 配置。")
        root = finance_logo_store.approved_root()
        if root.is_symlink() or root.is_junction():
            raise CommandError("无法审计：本机原图目录不能是链接或挂载目录。未改动文件。")
        rows = audit(root, manifest(root / "approved.json"), manifest(logos.MANIFEST))
        if opts["format"] == "tsv":
            self.stdout.write("\t".join(COLUMN_NAMES))
            for row in sorted(rows, key=lambda row: (GROUPS.index((row.region, row.security)), row.symbol)):
                if row.status != "verified":
                    self.stdout.write("\t".join(map(tsv_cell, (row.region, row.security, row.symbol, row.display,
                                                             row.name, row.status, row.reason))))
            return
        counts = Counter((r.region, r.security, r.status) for r in rows)
        names = {"us": "美股", "hk": "港股", "stock": "股票", "etf": "ETF"}
        for region, security in GROUPS:
            statuses = ("verified", "missing", "invalid", "duplicate")
            n = {status: counts[region, security, status] for status in statuses}
            self.stdout.write(f"{names[region]} {names[security]}：目录 {sum(n.values())} · 已核验 {n['verified']} · "
                              f"缺少 {n['missing']} · 无效 {n['invalid']} · 重复 {n['duplicate']}")
