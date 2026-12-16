from _thread import interrupt_main
import getpass
import json
import os
import secrets
import sys
import threading
import warnings
import webbrowser
from urllib.request import ProxyHandler, build_opener

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import BaseCommand, CommandError, call_command
from django.db import transaction
from waitress.server import create_server

from personalos.wsgi import application
from portal import finance_alpaca, finance_logo_store
from portal.finance_us_labels import initialize_owner_labels
from portal.seed import seed_demo
from portal.paper_seed import seed_papers
from portal.sync import worker


if os.name == "nt":
    import _winapi


def wait_for_restart(handle, stop, server):
    while not stop.is_set():
        if _winapi.WaitForSingleObject(handle, 250) == _winapi.WAIT_OBJECT_0:
            interrupt_main()
            server.pull_trigger()
            return


def read_alpaca_credentials():
    if not sys.stdin or not sys.stdin.isatty():
        raise CommandError("需要交互终端，不能重定向密钥输入。")
    # getpass otherwise warns and falls back to plain input if echo cannot be disabled.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            pair = tuple(getpass.getpass(f"Alpaca {field}（不回显）: ").strip()
                         for field in ("API Key ID", "Secret Key"))
        except (getpass.GetPassWarning, OSError, EOFError, KeyboardInterrupt):
            raise CommandError("无法安全读取 Alpaca 凭据，已取消启动。请在交互终端重试。") from None
    if any(not value or not value.isascii() or not value.isprintable() or " " in value for value in pair):
        raise CommandError("Alpaca ID 和 Secret 均不能为空或包含空白及非 ASCII 字符。")
    return pair


class Command(BaseCommand):
    help = "初始化并运行本机 PersonalOS 网站。"
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--no-browser", action="store_true")
        parser.add_argument("--port", type=int)
        parser.add_argument("--alpaca", action="store_true", help="在本机终端为本次服务隐藏输入 Alpaca 密钥。")

    def handle(self, *args, **options):
        if options["alpaca"] and not finance_logo_store.local_profile():
            raise CommandError("仅未配置 HTTPS 代理的本机正式版和测试版可使用 --alpaca。")
        port = options["port"] or settings.PORT
        url = f"http://127.0.0.1:{port}/"
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(url + "health/", timeout=1) as response:
                running = json.load(response)
        except (OSError, ValueError):
            running = {}
        if running.get("service") == "PersonalOS" and running.get("profile") == settings.PROFILE:
            active_release = running.get("release")
            if active_release != settings.RELEASE:
                raise CommandError(
                    f"{settings.PROFILE_LABEL}仍在运行 {active_release}，"
                    f"请在原启动窗口停止服务后再启动 {settings.RELEASE}。"
                )
            if options["alpaca"]:
                raise CommandError("该实例已在运行，请先停止旧服务再配置本次密钥。")
            self.stdout.write(f"{settings.PROFILE_LABEL} 已在运行：{url}")
            if not options["no_browser"]:
                webbrowser.open(url)
            return
        try:
            proxy = ({"trusted_proxy": "127.0.0.1", "trusted_proxy_headers": {"x-forwarded-proto"}}
                     if settings.PROFILE == "peer-local" and settings.HTTPS_HOST else {})
            if settings.PROFILE in {"local", "test"}:
                # Keep them untrusted, but preserve for the optional data
                # providers' loopback-only request checks in Django.
                proxy["clear_untrusted_proxy_headers"] = False
            server = create_server(application, host="127.0.0.1", port=port, threads=6, **proxy)
        except OSError as exc:
            raise CommandError(f"端口 {port} 已被占用：{exc}") from exc
        stop = threading.Event()
        restart_handle = restart_watcher = sync_worker = None
        try:
            if options["alpaca"]:
                finance_alpaca.set_console_credentials(read_alpaca_credentials())
            call_command("check")
            call_command("migrate", interactive=False, verbosity=0)
            call_command("collectstatic", interactive=False, verbosity=0)
            user_model = get_user_model()
            with transaction.atomic():
                if not user_model.objects.filter(is_superuser=True).exists():
                    password = secrets.token_urlsafe(20)
                    user_model.objects.create_superuser("admin", password=password)
                    credentials = settings.DATA_ROOT / "首次登录.txt"
                    credentials.write_text(f"管理员：admin\n初始密码：{password}\n登录后可修改密码。\n", encoding="utf-8")
            if initialize_owner_labels() is False:
                self.stderr.write("未能创建美股中文名文件，现有文件未更改，仍可读取版本补录。")
            if settings.PROFILE == "test":
                seed_demo()
                seed_papers()
            if not settings.PROFILE.startswith("peer-"):
                sync_worker = threading.Thread(target=worker, args=(stop,), daemon=True)
                sync_worker.start()
            if os.name == "nt":
                restart_handle = _winapi.CreateEventW(0, True, False, fr"Local\PersonalOS.RunLocal.{os.getpid()}")
                restart_watcher = threading.Thread(target=wait_for_restart, args=(restart_handle, stop, server), daemon=True)
                restart_watcher.start()
            self.stdout.write(f"PersonalOS {settings.RELEASE} · {settings.PROFILE_LABEL}  {url}\n"
                              f"后台：{url}admin/\n初始账号文件：{settings.DATA_ROOT / '首次登录.txt'}\n"
                              "在此窗口按 Ctrl+C 可停止服务。")
            if finance_logo_store.local_profile():
                if finance_alpaca.configured():
                    self.stdout.write("Alpaca：已读取凭据，尚未验证授权。请在本站登录管理员后查看行情。")
                else:
                    script = "启动PersonalOS.cmd" if settings.PROFILE == "local" else "启动测试版.cmd"
                    self.stdout.write(f"Alpaca：未读取到完整凭据。需要时请在项目目录运行 .\\{script} -Alpaca。")
            self.stdout.flush()
            if not options["no_browser"]:
                threading.Timer(0.7, lambda: webbrowser.open(url)).start()
            server.run()
        except KeyboardInterrupt:
            pass
        finally:
            if options["alpaca"]:
                finance_alpaca.set_console_credentials(None)
            stop.set()
            server.close()
            if restart_watcher is not None:
                restart_watcher.join()
            if restart_handle is not None:
                _winapi.CloseHandle(restart_handle)
            if sync_worker is not None:
                sync_worker.join(timeout=5)
