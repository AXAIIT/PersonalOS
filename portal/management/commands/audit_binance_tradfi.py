"""Compare official snapshots without modifying the catalog or sending trade requests."""
from datetime import UTC, datetime
import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
import requests

from portal import finance_catalog_audit as audit, finance_tradfi


URLS = {"stocks": audit.STOCKS_URL, "tokenized": audit.TOKENIZED_URL,
        "futures": audit.FUTURES_URL, "nasdaq": audit.NASDAQ_URL, "other": audit.OTHER_URL}
AUTHENTICATED = {"stocks", "tokenized"}


def load_input(path):
    with Path(path).open("rb") as stream:
        data = stream.read(audit.LIMIT + 1)
    if len(data) > audit.LIMIT:
        raise ValueError("输入名单过大。")
    return data


def fetch(name, key):
    headers = {"X-MBX-APIKEY": key} if name in AUTHENTICATED else {}
    with requests.get(URLS[name], headers=headers, allow_redirects=False, stream=True, timeout=(3, 12)) as response:
        if response.status_code != 200:
            # Don't print untrusted error HTML, headers, URLs with parameters or credentials.
            raise ValueError(f"来源 {name} 返回 HTTP {response.status_code}；未重试或切换站点。")
        body = bytearray()
        for part in response.iter_content(65536):
            body.extend(part)
            if len(body) > audit.LIMIT:
                raise ValueError(f"来源 {name} 的名单过大。")
        return bytes(body)


class Command(BaseCommand):
    help = ("只读核对币安 Stocks、bStocks 和永续合约。仅提供 nasdaq/other 时，"
            "免密钥核对美股身份，不作为币安准入依据，不修改目录。")

    def add_arguments(self, parser):
        for name in URLS:
            parser.add_argument(f"--{name}-file", metavar="PATH")
        parser.add_argument("--fetch", nargs="+", choices=URLS, metavar="SOURCE")
        parser.add_argument("--as-of", help="仅限离线文件：按带时区的 ISO 8601 时间复核上下架。")

    def handle(self, *args, **options):
        selected = set(options["fetch"] or ())
        as_of = None
        if options["as_of"] is not None:
            if selected:
                raise CommandError("--as-of 仅用于离线名单，不能与 --fetch 同时使用。")
            try:
                instant = datetime.fromisoformat(options["as_of"])
                if not instant.tzinfo:
                    raise ValueError
                as_of = instant.astimezone(UTC)
            except (ValueError, OverflowError):
                raise CommandError("--as-of 需要带时区的 ISO 8601 时间。") from None
        key = os.environ.get("BINANCE_STOCKS_CATALOG_KEY", "").strip() if selected & AUTHENTICATED else ""
        if bool(selected & AUTHENTICATED) and not key:
            raise CommandError("Stocks 或 bStocks 需本机配置 BINANCE_STOCKS_CATALOG_KEY（只读 API Key）。")
        try:
            data = {}
            for name in URLS:
                path = options[f"{name}_file"]
                if path and name in selected:
                    raise ValueError(f"来源 {name} 只能选择本地名单或直接读取。")
                if path:
                    data[name] = load_input(path)
                elif name in selected:
                    data[name] = fetch(name, key)
            if not data:
                raise ValueError("请至少指定一份名单；免密钥核对可用 --fetch nasdaq other。")
            result = audit.build_report(instruments=finance_tradfi.INSTRUMENTS, inputs=data, now=as_of)
            result["inputMode"] = {name: "官方实时请求" if name in selected else "本机文件（范围以该文件为准）"
                                   for name in data}
        except requests.RequestException:
            raise CommandError("行情名单请求失败；未执行会更改账户或交易的操作。") from None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            if isinstance(exc, (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError)):
                raise CommandError("读取名单失败或文件结构不符；未改动目录。") from None
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
