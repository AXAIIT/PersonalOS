"""Round-trip paper records over two isolated loopback servers."""
import io
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile

from bs4 import BeautifulSoup
from PIL import Image
import requests


ROOT = Path(__file__).resolve().parents[1]
OLD_RELEASE = "v0.1.12"


def free_port():
    with socket.socket() as binding:
        binding.bind(("127.0.0.1", 0))
        return binding.getsockname()[1]


def wait_for(check, description, timeout=24):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            value = check()
            if value:
                return value
        except requests.RequestException:
            pass
        time.sleep(.3)
    raise AssertionError(description)


class Site:
    def __init__(self, source, data, profile):
        self.source = source
        self.data = data
        self.profile = profile
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.session = requests.Session()
        self.session.trust_env = False
        self.process = None

    def start(self, release):
        self.process = subprocess.Popen(
            [sys.executable, "-s", "manage.py", "runlocal", "--port", str(self.port), "--no-browser"],
            cwd=self.source, env=dict(os.environ, PERSONALOS_PROFILE=self.profile, PERSONALOS_DATA_ROOT=str(self.data)),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        wait_for(lambda: self.get("/health/", anonymous=True).json()["release"] == release, "服务未启动")
        credentials = (self.data / self.profile / "首次登录.txt").read_text(encoding="utf-8")
        password = re.search(r"初始密码：(\S+)", credentials)[1]
        response = self.post("/admin/login/", {"username": "admin", "password": password})
        assert response.status_code == 302
        assert self.get("/admin/").status_code == 200

    def stop(self):
        if self.process:
            self.process.terminate()
            self.process.wait(timeout=8)
            self.process = None

    def get(self, route, *, anonymous=False):
        if not anonymous:
            return self.session.get(self.url + route, timeout=5)
        with requests.Session() as visitor:
            visitor.trust_env = False
            return visitor.get(self.url + route, timeout=5)

    def post(self, route, data, *, referer=None, files=None):
        form = self.get(referer or route)
        csrf = BeautifulSoup(form.text, "html.parser").select_one('[name="csrfmiddlewaretoken"]')["value"]
        return self.session.post(self.url + route, data={**data, "csrfmiddlewaretoken": csrf},
                                 files=files, timeout=12, allow_redirects=False)

    def record(self, identifier, auth):
        inventory = self.session.get(self.url + "/sync/v1/inventory/", headers=auth, timeout=8)
        return next((row for row in inventory.json()["records"] if row["data"]["id"] == identifier), None)

    def revision(self, identifier):
        editor = self.get(f"/admin/edit/{identifier}/")
        return BeautifulSoup(editor.text, "html.parser").select_one('[name="base_version"]')["value"]

    def publish(self, identifier):
        route = f"/admin/preview/{identifier}/"
        soup = BeautifulSoup(self.get(route).text, "html.parser")
        ticket = soup.select_one('[name="ticket"]')["value"]
        response = self.post(f"/admin/action/{identifier}/publish/",
                             {"base_version": self.revision(identifier), "ticket": ticket}, referer=route)
        assert response.status_code == 302


def paper_fields(title, asset=None, version=0, *, existing=False):
    data = {"title": title, "source_url": "https://example.org/sync-paper", "method": r"公式 \(r=8\)",
            "base_version": version, "evidence-TOTAL_FORMS": 0, "evidence-INITIAL_FORMS": 0,
            "figures-TOTAL_FORMS": int(asset is not None), "figures-INITIAL_FORMS": int(bool(asset and existing))}
    if asset:
        data.update({"figures-0-asset": asset, "figures-0-alt": "回环测试图", "figures-0-caption": "测试图注"})
    return data


def run(data):
    from personalos import __version__

    archived = data / "previous-code"
    repo_archive = subprocess.check_output(["git", "archive", "--format=zip", OLD_RELEASE], cwd=ROOT)
    with ZipFile(io.BytesIO(repo_archive)) as release:
        release.extractall(archived)
    client = Site(ROOT, data, "test")
    server = Site(archived, data, "peer-test")
    if server.port == client.port:
        server.port = free_port()
        server.url = f"http://127.0.0.1:{server.port}"
    token = secrets.token_urlsafe(24)
    for profile in ("test", "peer-test"):
        (data / profile).mkdir()
    (data / "peer-test" / "sync.key").write_text(token, encoding="utf-8")
    (data / "test" / "sync.json").write_text(json.dumps({"url": server.url, "token": token}), encoding="utf-8")
    headers = {"Authorization": "Bearer " + token}

    try:
        client.start(__version__)
        image = io.BytesIO()
        Image.new("RGB", (24, 16), "#eee0cf").save(image, format="PNG")
        uploaded = client.post("/admin/assets/", {"label": "回环测试方法图"},
                               files={"file": ("sync.png", image.getvalue(), "image/png")})
        assert uploaded.status_code == 302
        matched = re.search(r'/admin/assets/([0-9a-f-]+)/delete/', client.get("/admin/assets/").text)
        asset = matched[1]
        draft = client.post("/admin/new/papers/", paper_fields("离线论文草稿", asset))
        assert draft.status_code == 302
        identifier = draft.headers["Location"].strip("/").split("/")[-1]
        public_route = f"/papers/{identifier}/"
        edit_route = f"/admin/edit/{identifier}/"
        assert client.get(public_route, anonymous=True).status_code == 404
        assert "请同步草稿" in client.get(f"/admin/preview/{identifier}/").text
        bookmark = client.post("/admin/new/bookmarks/",
                               {"title": "旧版兼容对照", "source_url": "https://example.org", "base_version": 0})
        assert bookmark.status_code == 302
        bookmark_id = bookmark.headers["Location"].strip("/").split("/")[-1]
        print("PASS 本地无目标站时保存论文及方法图，首次公开需目标站确认。", flush=True)

        server.start(OLD_RELEASE.removeprefix("v"))
        wait_for(lambda: server.record(bookmark_id, headers), "旧版未收到兼容收藏")
        assert server.record(identifier, headers) is None
        wait_for(lambda: "等待兼容版本" in client.get("/admin/sync/").text, "旧版等待状态未显示")
        print("PASS v0.1.12 在线时只接收兼容条目，新论文仍在队列。", flush=True)

        server.stop()
        server.source = ROOT
        server.start(__version__)
        synced = wait_for(lambda: server.record(identifier, headers), "升级后草稿未补传")
        assert synced["data"]["draft"]["title"] == "离线论文草稿"
        assert synced["data"]["draft"]["figures"][0]["asset"] == asset
        assert server.get(f"/files/{asset}/", anonymous=True).status_code == 404
        assert server.get(f"/files/{asset}/").content == image.getvalue()
        server.publish(identifier)
        wait_for(lambda: client.get(public_route, anonymous=True).status_code == 200, "线上公开版本未拉回本地")
        assert server.get(f"/files/{asset}/", anonymous=True).content == image.getvalue()
        print("PASS 同数据目录升级后补传草稿和附件，目标站发布后本地拉回公开版。", flush=True)

        server.stop()
        revision = client.revision(identifier)
        assert client.post(edit_route, paper_fields("本地离线新修改", asset, revision, existing=True)).status_code == 302
        assert "离线论文草稿" in client.get(public_route, anonymous=True).text
        client.stop()
        server.start(__version__)
        revision = server.revision(identifier)
        assert server.post(edit_route, paper_fields("目标站同时修改", asset, revision, existing=True)).status_code == 302
        client.start(__version__)
        conflict = wait_for(lambda: "有冲突" in client.get("/admin/sync/").text and client.get("/admin/sync/").text,
                            "重连后未显示双端修改冲突")
        assert "本地离线新修改" in conflict and "目标站同时修改" in conflict
        operation = BeautifulSoup(conflict, "html.parser").select_one('[name="op"]')["value"]
        client.post("/admin/sync/", {"action": "resolve", "op": operation, "choice": "local"})
        wait_for(lambda: server.record(identifier, headers)["data"]["draft"]["title"] == "本地离线新修改",
                 "保留本地后未补传")
        assert "离线论文草稿" in server.get(public_route, anonymous=True).text
        server.publish(identifier)
        wait_for(lambda: "本地离线新修改" in client.get(public_route, anonymous=True).text, "再发布未到达本地")
        assert server.post(f"/admin/action/{identifier}/unpublish/",
                           {"base_version": server.revision(identifier)}, referer=edit_route).status_code == 302
        wait_for(lambda: client.get(public_route, anonymous=True).status_code == 404, "撤回未到达本地")
        assert client.get(f"/files/{asset}/", anonymous=True).status_code == 404
        assert server.get(f"/files/{asset}/", anonymous=True).status_code == 404
        print("PASS 离线并发修改保留双方版本，解决后重新预览发布，撤回拦截两端旧附件。", flush=True)
    finally:
        client.stop()
        server.stop()
        client.session.close()
        server.session.close()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with TemporaryDirectory(prefix="personalos-papers-sync-") as folder:
        run(Path(folder))
