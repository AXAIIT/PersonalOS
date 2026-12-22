"""Offline display labels, keyed by listing *and* exact security identity."""
import json
import os
import re
import stat
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import NamedTuple
from urllib.parse import urlsplit

from .finance_catalog_audit import SYMBOL
from .finance_us_roster import QUALIFIED_COLLISIONS, VENUES


HAN = re.compile(r"[\u3400-\u9fff]")
LABEL_FILE = "finance_us_labels.json"
SEED_FILE = Path(__file__).with_name("finance_us_labels_seed.json")
MAX_BYTES = 8 * 1024 * 1024


class Label(NamedTuple):
    venue: str
    group: str
    full: str
    chinese: str
    kind: str
    source: str


def normalized_name(full):
    # Never discard numbers, punctuation, class, leverage, direction or maturity.
    return " ".join(full.split()).casefold()


def valid_source(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (len(url) <= 1024 and url.startswith("https://")
            and re.fullmatch(r"(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}", parts.netloc)
            and not re.search(r"""[\s<>"'\\]""", url))


def index_labels(rows):
    """Fail closed for a malformed document, including conflicting duplicate tickers."""
    if not isinstance(rows, list) or len(rows) > 30000:
        return {}
    labels = {}
    for row in rows:
        if (not isinstance(row, list) or len(row) != 7
                or not all(isinstance(s, str) and s and s.isprintable() and s == s.strip() for s in row)):
            return {}
        code, venue, group, full, chinese, kind, url = row
        if (not SYMBOL.fullmatch(code) or code in labels or code in QUALIFIED_COLLISIONS
                or venue not in VENUES or group not in ("美股", "ETF") or len(full) > 255
                or len(chinese) > 64 or not HAN.search(chinese) or re.search("[<>]", chinese)
                or kind not in ("中文名", "译名") or not valid_source(url)):
            return {}
        labels[code] = Label(venue, group, normalized_name(full), chinese, kind, url)
    return labels


def _revision(path):
    if path.parent.is_symlink() or path.parent.is_junction():
        return None
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
        return None
    return _file_revision(info)


def _file_revision(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@lru_cache(maxsize=4)
def _parse(content):
    # A same-length correction can preserve all timestamps. Cache parsing,
    # not file reads; the owner loads one snapshot per request, not per row.
    return index_labels(json.loads(content.decode("utf-8-sig")))


def _document(path, revision):
    # Check replacements on every request, not once for every row or only on startup.
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        # Windows lstat can report creation time in ctime while fstat reports
        # change time. Compare ctime only between calls to the same API.
        opened = _file_revision(info)
        if not stat.S_ISREG(info.st_mode) or opened[:4] != revision[:4]:
            raise OSError("Labels changed before reading")
        content = stream.read(MAX_BYTES + 1)
        if _file_revision(os.fstat(stream.fileno())) != opened:
            raise OSError("Labels changed while reading")
    if len(content) != revision[2] or _revision(path) != revision:
        raise OSError("Labels changed while reading")
    return content, _parse(content)


def _read(path):
    try:
        revision = _revision(path)
        if revision:
            return _document(path, revision)
    except (OSError, ValueError, RecursionError):
        pass
    return b"", {}


def load_labels(path):
    return _read(path)[1]


REVIEWED = load_labels(Path(__file__).with_name(LABEL_FILE))
# Pin pre-existing bundled aliases to the normalized English legal names
# of the reviewed roster, without bundling the private directory itself.
BUNDLED_IDENTITIES = json.loads(Path(__file__).with_name("finance_us_alias_pins.json").read_text(encoding="utf-8"))


def recycled_ticker(code, full, original):
    pin = BUNDLED_IDENTITIES.get(code)
    if pin:
        return sha256(normalized_name(full).encode()).hexdigest() != pin
    # A bundled English legal name is itself the comparison key.
    return not HAN.search(original) and normalized_name(full) != normalized_name(original)


def _local_directory():
    from django.conf import settings
    if settings.PROFILE in {"local", "test"} and not settings.HTTPS_HOST:
        return settings.TRADFI_PROJECT_DATA


def initialize_owner_labels():
    """Publish a complete copy once; never modify a pre-existing personal file."""
    directory = _local_directory()
    if directory is None:
        return
    content, seed = _read(SEED_FILE)
    if not seed:
        return
    target = directory / LABEL_FILE
    try:
        if directory.is_symlink() or directory.is_junction() or os.path.lexists(target):
            return
        directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=directory, prefix=".labels-", delete_on_close=False) as temp:
            temp.write(content)
            temp.close()
            # Link an already complete file, never clobbering a concurrent start or user edit.
            os.link(temp.name, target)
    except FileExistsError:
        pass
    except OSError:
        # A read-only checkout must not block startup or release-provided labels.
        return False


def release_labels():
    """Bundled labels only; never touches the personal filename."""
    return ({}, load_labels(SEED_FILE)) if _local_directory() is not None else ({}, {})


def owner_labels():
    """One snapshot for this owner request; personal and release sources stay separate."""
    directory = _local_directory()
    if directory is None:
        return {}, {}
    return load_labels(directory / LABEL_FILE), load_labels(SEED_FILE)


def lookup(code, entry, full, *, local_labels=None):
    if not full:
        return None, ""
    identity = (entry["venue"], entry["group"], normalized_name(full))
    personal, seed = local_labels or ({}, {})
    local, released = personal.get(code), seed.get(code)
    if local == released:
        local = None  # The automatic copy is not a hand-entered correction.
    reviewed = REVIEWED.get(code)
    # An explicit Chinese name outranks a translation. Callers choose whether
    # to supply the private, version-only or neither set.
    candidates = ((local, "本机补录"), (released, "版本补录"), (reviewed, "项目收录"))
    for kind in ("中文名", "译名"):
        for label, origin in candidates:
            if label and label.kind == kind and label[:3] == identity:
                if (origin == "项目收录" and label.kind == "中文名"
                        and re.fullmatch(r"https://www\.wikidata\.org/wiki/Q[1-9][0-9]*", label.source)):
                    origin = "维基数据"
                return label, origin
    return None, ""
