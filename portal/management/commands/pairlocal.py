import json
import os
import secrets
from django.conf import settings
from django.core.management import BaseCommand, CommandError
from portal.sync import token


class Command(BaseCommand):
    help = "将同组的本地客户端与回环同步演练站配对。"

    def handle(self, *args, **options):
        if not settings.PROFILE.startswith("peer-"):
            raise CommandError("请选择 peer-test 或 peer-local 配置。")
        client = settings.PROFILE.removeprefix("peer-")
        directory = settings.DATA_ROOT.parent / client
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "sync.json"
        config = {"url": f"http://127.0.0.1:{settings.PORT}", "token": token()}
        if path.exists() and json.loads(path.read_text(encoding="utf-8")) != config:
            raise CommandError("客户端已配对其他站点，未更改连接。")
        temp = path.with_suffix("." + secrets.token_hex(5))
        temp.write_text(json.dumps(config), encoding="utf-8")
        os.replace(temp, path)
        self.stdout.write("已配对同组的本机演练站。")
