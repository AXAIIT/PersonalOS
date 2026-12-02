"""Verify the local stack against a disposable Wagtail project."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener


# Bind to an available loopback port and report it only after the socket is ready.
SERVER = """
from envcheck.wsgi import application
from waitress.server import create_server

server = create_server(application, host="127.0.0.1", port=0)
print(server.effective_port, flush=True)
server.run()
"""


def main():
    if sys.prefix == sys.base_prefix and Path(sys.prefix).name.casefold() != "personalos":
        raise SystemExit("请使用 PersonalOS 环境中的 Python 运行验证。")

    python = sys.executable
    subprocess.run([python, "-I", "-m", "pip", "check"], check=True)
    with TemporaryDirectory(prefix="personalos-check-") as temp:
        subprocess.run(
            [python, "-m", "wagtail.bin.wagtail", "start", "envcheck"],
            cwd=temp, check=True, timeout=60,
        )
        project = Path(temp) / "envcheck"
        env = dict(os.environ, DJANGO_SETTINGS_MODULE="envcheck.settings.dev")
        for args in (["check"], ["migrate", "--noinput", "--verbosity", "0"]):
            subprocess.run(
                [python, "manage.py", *args], cwd=project, env=env,
                check=True, timeout=120,
            )

        with subprocess.Popen(
            [python, "-c", SERVER], cwd=project, env=env,
            stdout=subprocess.PIPE, text=True,
        ) as server:
            try:
                port = server.stdout.readline().strip()
                if not port.isdigit():
                    raise RuntimeError("Waitress 未能启动，请查看上方错误。")
                browser = build_opener(ProxyHandler({}))
                for path, expected_path in (("/", "/"), ("/admin/", "/admin/login/")):
                    with browser.open(f"http://127.0.0.1:{port}{path}", timeout=15) as response:
                        final_path = urlsplit(response.url).path
                        body = response.read().lower()
                        if response.status != 200 or final_path != expected_path or b"<html" not in body:
                            raise RuntimeError(f"{path} 未返回预期页面：{response.status} {final_path}")
                        if path == "/admin/" and b'name="password"' not in body:
                            raise RuntimeError("后台登录表单缺少密码字段。")
                        print(f"{path} -> {final_path} HTTP {response.status}")
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
