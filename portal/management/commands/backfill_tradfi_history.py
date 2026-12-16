"""Import only completed, already authorized original-market daily series."""

import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date
from pathlib import Path
from time import monotonic, time

from django.core.management.base import BaseCommand, CommandError

from portal import finance_alpaca, finance_latest, finance_tradfi as tradfi
from portal import finance_tradfi_supplement as supplement


def connect(*, create):
    target = supplement.path()
    if target.is_symlink() or (target.exists() and tradfi.archive_path().is_file()
                              and target.samefile(tradfi.archive_path())):
        raise CommandError("补充档案不得链接到其他文件。")
    if create:
        try:
            target.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            create = False
    db = sqlite3.connect(target.resolve().as_uri() + ("?mode=rw" if create else "?mode=ro"), uri=True)
    # Existing databases may be reopened for writing, but only after the
    # supplement's format marker has been verified with a read-only handle.
    if create:
        with db:
            db.execute("BEGIN IMMEDIATE")
            for sql in tradfi.TABLES:
                db.execute(sql)
            db.execute("CREATE TABLE attempts (symbol TEXT PRIMARY KEY, attempted REAL NOT NULL) WITHOUT ROWID")
            db.execute("CREATE TABLE blocked (feed TEXT PRIMARY KEY, until REAL NOT NULL) WITHOUT ROWID")
            db.execute("CREATE TABLE credits (feed TEXT NOT NULL, requested REAL NOT NULL)")
            db.execute(f"PRAGMA application_id={supplement.APPLICATION_ID}")
        db.execute("PRAGMA foreign_keys=ON")
    elif db.execute("PRAGMA application_id").fetchone() != (supplement.APPLICATION_ID,):
        db.close()
        raise CommandError("补充档案格式不符，未改动任何市场档案。")
    return db


def writer():
    target = supplement.path()
    if not target.exists():
        db = connect(create=True)
        # Concurrent first open may have returned a readonly connection.
        db.close()
    with closing(connect(create=False)):
        pass
    db = sqlite3.connect(target.resolve().as_uri() + "?mode=rw", uri=True, timeout=10)
    if db.execute("PRAGMA application_id").fetchone() != (supplement.APPLICATION_ID,):
        db.close()
        raise CommandError("补充档案格式不符，未改动任何市场档案。")
    db.execute("PRAGMA foreign_keys=ON")
    return db


def provider(feed, symbol, entry, limit, floor):
    try:
        if feed == "sip":
            return finance_alpaca.historical_daily(symbol, entry, limit=limit, floor=floor)
        return finance_latest._hk_history(symbol, entry, limit=limit, floor=floor)
    except (*supplement.FAILURE, finance_latest.requests.RequestException, IndexError):
        return {"state": "invalid-or-unavailable"}


def reserve(db, feed, symbol):
    """Respect prior runs and share the bounded HK request budget locally."""
    now = time()
    with db:
        db.execute("BEGIN IMMEDIATE")
        block = db.execute("SELECT until FROM blocked WHERE feed=?", (feed,)).fetchone()
        if block and block[0] > now:
            return False
        db.execute("DELETE FROM credits WHERE requested<=?", (now - 60,))
        credit = db.execute("SELECT COUNT(*) FROM credits WHERE feed=?", (feed,)).fetchone()[0]
        if credit >= (8 if feed == "twelve-data-eod" else 50):
            return False
        db.execute("INSERT INTO credits VALUES (?,?)", (feed, now))
        db.execute("INSERT INTO attempts VALUES (?,?) "
                   "ON CONFLICT(symbol) DO UPDATE SET attempted=excluded.attempted", (symbol, now))
        return True


def stop_provider(db, feed):
    end = finance_alpaca._retry_at if feed == "sip" else finance_latest._retry_at
    until = time() + max(60, end - monotonic())
    with db:
        db.execute("INSERT INTO blocked VALUES (?,?) ON CONFLICT(feed) DO UPDATE SET until=MAX(until, excluded.until)",
                   (feed, until))


class Command(BaseCommand):
    help = "本机管理员专用：分批补齐已核验港股／美股日线，默认预演；不更新原归档或混合来源。"

    def add_arguments(self, parser):
        parser.add_argument("--region", choices=("us", "hk"))
        parser.add_argument("--type", choices=("stock", "etf"))
        parser.add_argument("--symbols", nargs="+")
        parser.add_argument("--identity-floors", type=Path, help="逐个现行证券已核实的代码、身份起始日及官网证据 JSON")
        parser.add_argument("--limit", type=int, default=8, help="单批请求标的数上限（1–50）")
        parser.add_argument("--bars", type=int, default=600, help="每标的已完成日线最多根数（1–1000）")
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--confirm-local-storage", action="store_true", help="确认当前来源、套餐和交易所允许本机存储")
        parser.add_argument("--retain-days", type=int, help="按已获许可的保留天数设置，用于停止显示及清理（1–30）")
        parser.add_argument("--purge-expired", action="store_true", help="只清理已到期的补充数据；默认预演")

    def handle(self, **opts):
        if not supplement.local_profile():
            raise CommandError("仅限未设置公共 HTTPS 主机的 local/test 本机配置。")
        limit, count, retain = opts["limit"], opts["bars"], opts["retain_days"]
        if not 1 <= limit <= 50 or not 1 <= count <= supplement.MAX_ROWS:
            raise CommandError("--limit 须为 1–50；--bars 须为 1–1000。")
        if opts["purge_expired"]:
            return self.purge(opts["apply"])
        if opts["apply"] and not (opts["confirm_local_storage"] and retain is not None
                                  and 1 <= retain <= supplement.MAX_RETAIN_DAYS):
            raise CommandError("写入须同时提供 --confirm-local-storage 和 --retain-days（1–30）。")
        requested = set()
        for code in opts["symbols"] or ():
            code = code.upper()
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,19}", code, re.ASCII):
                raise CommandError("标的代码格式无效；请使用目录内代码。")
            requested.add(code)
        visible = tradfi.visible_catalog()
        reviewed = {}
        if opts["identity_floors"]:
            try:
                with opts["identity_floors"].open("rb") as stream:
                    raw = stream.read(4 * 1024 * 1024 + 1)
                if len(raw) > 4 * 1024 * 1024 or not isinstance(reviewed := json.loads(raw), dict):
                    raise ValueError("Invalid evidence file")
            except supplement.FAILURE:
                raise CommandError("身份起始日证据文件无效，未下载。") from None
        scoped = {code: entry for code, entry in visible.items() if (
            (not opts["region"] or supplement.region(entry) == opts["region"])
            and (not opts["type"] or tradfi.asset_type(entry) == opts["type"])
            and (not requested or code in requested))}
        for code in sorted(requested - scoped.keys()):
            self.stdout.write(f"未入本次目录范围：{code}")
        original = tradfi.original_preview_series(local_preview=True)
        existing, attempts = {}, {}
        if supplement.path().exists() or supplement.path().is_symlink():
            with closing(connect(create=False)) as db:
                existing = {code for (code,) in db.execute("SELECT symbol FROM series WHERE period='1d'")}
                attempts = dict(db.execute("SELECT symbol, attempted FROM attempts"))
        staged, stats = [], Counter()
        for symbol, entry in scoped.items():
            if (symbol, "1d") in original:
                stats["已有原归档"] += 1
            elif not (feed := supplement.feed_for(symbol, entry)):
                stats["缺少安全身份或来源"] += 1
                if requested:
                    self.stdout.write(f"{symbol} · 缺少安全身份或来源")
            elif symbol in existing:
                stats["已有补充记录（含过期）"] += 1
            else:
                try:
                    floor = supplement.verified_floor(symbol, entry, reviewed.get(symbol))
                    if not floor:
                        stats["缺少现行证券身份起始日"] += 1
                        if requested:
                            self.stdout.write(f"{symbol} · 尚无现行证券身份起始日")
                        continue
                except supplement.FAILURE:
                    stats["身份起始日证据无效"] += 1
                    continue
                staged.append((symbol, entry, feed, floor))
        staged.sort(key=lambda item: (attempts.get(item[0], 0), item[0]))
        self.stdout.write(f"目录 {len(scoped)} · 待补 {len(staged)} · 本批上限 {limit} · 每标的最多 {count} 根")
        if not opts["apply"]:
            self.stdout.write("预演：未访问行情源，也未写入文件。")
            for code, _, feed, floor in staged[:limit]:
                self.stdout.write(f"{code} · {supplement.SOURCES[feed][0]} · 身份起始 {floor['since']}")
            self.report(stats)
            return
        configured = {"sip": finance_alpaca.configured(), "twelve-data-eod": bool(os.getenv("TWELVE_DATA_API_KEY", "").strip())}
        ready = []
        for symbol, entry, feed, floor in staged:
            if configured[feed]:
                ready.append((symbol, entry, feed, floor))
            else:
                stats["未配置 " + supplement.SOURCES[feed][0]] += 1
        if ready:
            self.import_batch(ready, count, limit, retain, stats)
        self.report(stats)

    def import_batch(self, ready, count, limit, retain, stats):
        paused, attempted = set(), 0
        with closing(writer()) as db:
            for symbol, entry, feed, floor in ready:
                if attempted >= limit:
                    break
                if feed in paused or not reserve(db, feed, symbol):
                    stats["等待来源配额或权限"] += 1
                    paused.add(feed)
                    continue
                attempted += 1
                result = provider(feed, symbol, entry, count, date.fromisoformat(floor["since"]))
                state = result.get("state")
                if state == "limited":
                    stop_provider(db, feed)
                    paused.add(feed)
                elif state in {"restricted", "unconfigured"}:
                    paused.add(feed)
                if state != "ok" or not result.get("rows"):
                    message = {"limited": "来源限流，本批停查该来源", "restricted": "来源未授权",
                               "unconfigured": "未配置来源"}.get(state, "无可用或可核验的数据")
                    stats[message] += 1
                    self.stdout.write(f"{symbol} · {message}")
                    continue
                try:
                    now = int(time())
                    checked = supplement.validated_rows(result["rows"], entry, now=now, floor=floor)
                    if len(checked) > count:
                        raise ValueError("Too many bars")
                    meta = supplement.metadata(symbol, entry, feed, checked, now, retain, floor)
                except supplement.FAILURE:
                    stats["数据校验失败"] += 1
                    self.stdout.write(f"{symbol} · 数据校验失败")
                    continue
                if (symbol, "1d") in tradfi.original_preview_series(symbol, local_preview=True, periods={"1d"}):
                    stats["已有原归档"] += 1
                    continue
                with db:
                    added = db.execute("INSERT OR IGNORE INTO series VALUES (?,?,?)",
                                       (symbol, "1d", json.dumps(meta, ensure_ascii=False))).rowcount
                    if added:
                        db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?,?,?)",
                                       ((symbol, "1d", *row) for row in checked))
                if added:
                    stats["已补标的"] += 1
                    self.stdout.write(f"{symbol} · {supplement.SOURCES[feed][0]} · {len(checked)} 根")

    def purge(self, apply):
        if not supplement.path().exists() and not supplement.path().is_symlink():
            self.stdout.write("无补充档案。")
            return
        with closing(writer() if apply else connect(create=False)) as db, db:
            predicate = "period='1d' AND CASE WHEN json_valid(metadata) THEN json_extract(metadata, '$.expiresAt') END<=?"
            if apply:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
            values = (int(time()),)
            count = db.execute("SELECT COUNT(*) FROM series WHERE " + predicate, values).fetchone()[0]
            if apply:
                db.execute("DELETE FROM bars WHERE (symbol, period) IN (SELECT symbol, period FROM series WHERE " + predicate + ")", values)
                db.execute("DELETE FROM series WHERE " + predicate, values)
        self.stdout.write(f"{'已删除' if apply else '待删除'}过期补充序列 {count} 个；原归档未改动。")

    def report(self, stats):
        for message, n in sorted(stats.items()):
            self.stdout.write(f"{message}：{n}")
