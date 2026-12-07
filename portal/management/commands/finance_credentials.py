from getpass import getpass
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from portal import finance_credentials
from portal.finance_account import AccountError, verify


class Command(BaseCommand):
    help = "配置、检查或移除 Windows 本机的币安只读凭据。"

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("set", "check", "remove"))

    def handle(self, *args, **options):
        if settings.PROFILE != "local":
            raise CommandError("此命令仅用于本机日常版")
        action = options["action"]
        try:
            if action == "remove":
                finance_credentials.remove()
                self.stdout.write("已移除本机币安凭据")
                return
            if action == "set":
                if not sys.stdin.isatty():
                    raise CommandError("请在本机交互终端运行此命令")
                credentials = (getpass("币安只读 API Key: ").strip(), getpass("API Secret: ").strip())
            else:
                credentials = finance_credentials.read()
            if not credentials or not all(credentials):
                raise CommandError("缺少只读凭据")
            verify(credentials)
            if action == "set":
                finance_credentials.save(*credentials)
            self.stdout.write("币安只读权限验证通过")
        except AccountError as exc:
            raise CommandError(str(exc)) from None
        except (ValueError, OSError):
            raise CommandError("Windows 凭据管理器不可用或凭据无效") from None
