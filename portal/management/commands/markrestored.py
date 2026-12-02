import uuid
from django.conf import settings
from django.core.management import BaseCommand, CommandError
from portal.sync import state


class Command(BaseCommand):
    help = "在恢复同步站备份后生成新的恢复标识。"

    def handle(self, *args, **options):
        if not settings.PROFILE.startswith("peer-"):
            raise CommandError("此命令用于同步站。")
        row = state()
        row.epoch = uuid.uuid4()
        row.save(update_fields=["epoch"])
        self.stdout.write("恢复标识已更新。客户端重新连接后将提示核对差异。")
