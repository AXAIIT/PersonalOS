"""Compare official snapshots without modifying the catalog or sending trade requests."""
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
    help = "只读对账币安 Stocks、bStocks 和永续合约名单；不把数据直接写入金融模块。"

    def add_arguments(self, parser):
        for name in URLS:
            parser.add_argument(f"--{name}-file", metavar="PATH")
        parser.add_argument("--fetch", nargs="+", choices=URLS, metavar="SOURCE")

    def handle(self, *args, **options):
        selected = set(options["fetch"] or ())
        key = os.environ.get("BINANCE_STOCKS_CATALOG_KEY", "").strip()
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
            if not data.keys() & {"stocks", "tokenized", "futures"}:
                raise ValueError("请至少指定一份币安名单。")
            result = audit.build_report(instruments=finance_tradfi.INSTRUMENTS, inputs=data)
            result["inputMode"] = {name: "官方实时请求" if name in selected else "本机文件（范围以该文件为准）"
                                   for name in data}
        except requests.RequestException:
            raise CommandError("行情名单请求失败；未执行会更改账户或交易的操作。") from None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            if isinstance(exc, (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError)):
                raise CommandError("读取名单失败或文件结构不符；未改动目录。") from None
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
