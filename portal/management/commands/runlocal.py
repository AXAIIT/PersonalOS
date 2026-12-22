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
from portal import finance_alpaca, finance_credential_store as vault, finance_logo_store
from portal.finance_spot_collector import configured_worker as spot_capture_worker
from portal.finance_spot_kline_worker import configured_worker as spot_kline_worker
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
    if not vault.valid(pair):
        raise CommandError("Alpaca ID 和 Secret 均不能为空或包含空白及非 ASCII 字符。")
    return pair


class Command(BaseCommand):
    help = "初始化并运行本机 PersonalOS 网站。"
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--no-browser", action="store_true")
        parser.add_argument("--port", type=int)
        credentials = parser.add_mutually_exclusive_group()
        credentials.add_argument("--alpaca", action="store_true", help="为本次服务隐藏输入 Alpaca 密钥。")
        credentials.add_argument("--save-alpaca", action="store_true", help="更新当前用户的 Windows 凭据，正式版与测试版共用。")

    def alpaca_credentials(self, prompt, save):
        if not finance_logo_store.local_profile():
            return None
        # Either environment variable selects environment-only configuration; never mix pairs.
        override = "APCA_API_KEY_ID" in os.environ or "APCA_API_SECRET_KEY" in os.environ
        if prompt or save:
            pair = read_alpaca_credentials()
            if save:
                try:
                    vault.save(pair)
                except (OSError, ValueError):
                    raise CommandError("无法保存 Alpaca 凭据，请检查 Windows 凭据管理器，或用 -Alpaca 仅本次输入。") from None
                self.stdout.write("Alpaca：已保存到 Windows 凭据管理器，当前账户的测试版和正式版共用。")
                if override:
                    self.stdout.write("注意：下次启动时 APCA 环境变量优先于已保存凭据。")
            return pair
        if not override and vault.enabled():
            try:
                return vault.load()
            except (OSError, ValueError):
                self.stderr.write("无法读取 Windows 中的 Alpaca 凭据，可用 -SaveAlpaca 重新保存。")
        return None

    def handle(self, *args, **options):
        prompt, save = options["alpaca"], options["save_alpaca"]
        if (prompt or save) and not finance_logo_store.local_profile():
            raise CommandError("仅未配置 HTTPS 代理的本机正式版和测试版可使用 Alpaca 密钥选项。")
        if save and not vault.enabled():
            raise CommandError("保存 Alpaca 密钥需要启用 Windows 凭据管理器。")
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
            if prompt or save:
                raise CommandError("该实例已在运行，请先停止旧服务再配置密钥。")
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
        restart_handle = restart_watcher = sync_worker = spot_worker = kline_worker = None
        try:
            finance_alpaca.set_console_credentials(self.alpaca_credentials(prompt, save))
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
                spot_worker = threading.Thread(target=spot_capture_worker, args=(stop,), daemon=True,
                                               name="spot-archive")
                spot_worker.start()
                kline_worker = threading.Thread(target=spot_kline_worker, args=(stop,), daemon=True,
                                                name="spot-kline-maintenance")
                kline_worker.start()
            if os.name == "nt":
                restart_handle = _winapi.CreateEventW(0, True, False, fr"Local\PersonalOS.RunLocal.{os.getpid()}")
                restart_watcher = threading.Thread(target=wait_for_restart, args=(restart_handle, stop, server), daemon=True)
                restart_watcher.start()
            self.stdout.write(f"PersonalOS {settings.RELEASE} · {settings.PROFILE_LABEL}  {url}\n"
                              f"后台：{url}admin/\n初始账号文件：{settings.DATA_ROOT / '首次登录.txt'}\n"
                              "在此窗口按 Ctrl+C 可停止服务。")
            if finance_logo_store.local_profile():
                if finance_alpaca.configured():
                    self.stdout.write("Alpaca：已读取凭据，尚未验证授权。本机可直接在前台查看行情。")
                else:
                    script = "启动PersonalOS.cmd" if settings.PROFILE == "local" else "启动测试版.cmd"
                    flag = "-SaveAlpaca" if vault.enabled() else "-Alpaca"
                    self.stdout.write(f"Alpaca：未读取到完整凭据。需要时请在项目目录运行 .\\{script} {flag}。")
            self.stdout.flush()
            if not options["no_browser"]:
                threading.Timer(0.7, lambda: webbrowser.open(url)).start()
            server.run()
        except KeyboardInterrupt:
            pass
        finally:
            finance_alpaca.set_console_credentials(None)
            stop.set()
            server.close()
            if restart_watcher is not None:
                restart_watcher.join()
            if restart_handle is not None:
                _winapi.CloseHandle(restart_handle)
            if sync_worker is not None:
                sync_worker.join(timeout=5)
            if spot_worker is not None:
                spot_worker.join(timeout=5)
            if kline_worker is not None:
                kline_worker.join(timeout=8)
