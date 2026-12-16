"""Select the pinned local release, prepare dependencies, and launch one profile."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.getenv("LOCALAPPDATA", Path.home())) / "PersonalOS"


def local_code():
    if not (ROOT / ".git").exists():
        return ROOT  # Extracted release archive.
    def git(*args):
        return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True, encoding="utf-8").strip()
    ref = os.getenv("PERSONALOS_RELEASE_REF")
    if not ref:
        tags = git("tag", "--list", "--sort=-v:refname").splitlines()
        ref = next((tag for tag in tags if re.fullmatch(r"v\d+\.\d+\.\d+", tag)), None)
        if not ref:
            raise SystemExit("本地部署版需要稳定标签。请先获取标签，或通过 -Revision 明确指定本地提交。")
    commit = git("rev-parse", "--verify", ref + "^{commit}")
    releases = APP / "releases"
    dest = releases / commit
    if not dest.exists():
        releases.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=releases) as temp:
            archive = Path(temp) / "site.zip"
            git("archive", "--format=zip", "-o", str(archive), commit)
            stage = Path(temp) / "source"
            with zipfile.ZipFile(archive) as source:
                source.extractall(stage)
            try:
                stage.rename(dest)
            except FileExistsError:
                if not dest.is_dir():
                    raise
    return dest


def runtime(source, testing):
    lock = source / "requirements-windows-py313.lock"
    # Prefer the deployment interpreter when the checkout uses the same locked dependencies.
    expected = dict(line.split("==") for line in lock.read_text(encoding="utf-8").splitlines()
                    if line.strip() and not line.startswith("#"))
    probe = "import json,sys,importlib.metadata as m; v=json.loads(sys.argv[1]); sys.exit(any(m.version(k)!=x for k,x in v.items()))"

    def matches(python):
        return subprocess.run([str(python), "-I", "-c", probe, json.dumps(expected)],
                              stderr=subprocess.DEVNULL).returncode == 0

    python = Path(sys.executable)
    if matches(python):
        return str(python)
    if testing:
        digest = hashlib.sha256(lock.read_bytes() + (source / "requirements.txt").read_bytes()).hexdigest()
        env = APP / "runtimes" / ("dev-" + digest[:12])
        python = env / "Scripts" / "python.exe"
        if not python.is_file():
            subprocess.run([sys.executable, "-m", "venv", str(env)], check=True)
        if matches(python):
            return str(python)
    subprocess.run([str(python), "-I", "-m", "pip", "install", "--disable-pip-version-check",
                    "-r", str(source / "requirements.txt"), "-c", str(lock)], check=True)
    return str(python)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=["test", "local", "peer-test", "peer-local"])
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    testing = "test" in args.profile
    source = ROOT if testing else local_code()
    python = runtime(source, testing)
    env = dict(os.environ, PERSONALOS_PROFILE=args.profile, PERSONALOS_CHECKOUT_ROOT=str(ROOT),
               PYTHONUTF8="1", PYTHONNOUSERSITE="1")
    def manage(*parts):
        return subprocess.run([python, "manage.py", *parts], cwd=source, env=env, check=True)
    if os.name == "nt":
        restart = subprocess.run(["powershell.exe", "-NoProfile", "-File", str(ROOT / "scripts" / "stop_local.ps1"),
                                  "-ProfileName", args.profile, "-BasePython", sys.executable,
                                  "-RuntimePython", python, "-RuntimeDirectory", str(APP / "runtimes")])
        if restart.returncode:
            raise SystemExit("无法安全地停止旧实例，已取消启动。")
    if args.profile.startswith("peer-"):
        manage("pairlocal")
    if args.profile == "test" and not env.get("PERSONALOS_DATA_ROOT") and not (
            APP / "data" / "test" / "personalos.sqlite3").is_file():
        subprocess.run([python, str(ROOT / "scripts" / "refresh_test_data.py")], env=env, check=True)
    manage("runlocal", *(["--no-browser"] if args.no_browser else []))


if __name__ == "__main__":
    main()
