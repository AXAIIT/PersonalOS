"""Offline display labels, keyed by listing *and* exact security identity."""
import json
import re
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from .finance_catalog_audit import SYMBOL
from .finance_us_roster import QUALIFIED_COLLISIONS, VENUES


HAN = re.compile(r"[\u3400-\u9fff]")
LABEL_FILE = "finance_us_labels.json"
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


def load_labels(path):
    try:
        if (not path.is_file() or path.is_symlink() or path.parent.is_symlink() or path.parent.is_junction()
                or path.stat().st_size > MAX_BYTES):
            return {}
        return index_labels(json.loads(path.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, RecursionError):
        return {}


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


@lru_cache(maxsize=2)
def _owner_labels(project_data):
    # Same refresh policy as the reviewed roster: restart after changing files.
    return load_labels(project_data / LABEL_FILE)


def owner_labels():
    from django.conf import settings
    if settings.PROFILE not in {"local", "test"} or settings.HTTPS_HOST:
        return {}
    return _owner_labels(settings.TRADFI_PROJECT_DATA)


def lookup(code, entry, full, *, local_preview=False):
    if not full:
        return None, ""
    identity = (entry["venue"], entry["group"], normalized_name(full))
    local = owner_labels().get(code) if local_preview else None
    reviewed = REVIEWED.get(code)
    # An explicit Chinese name outranks a translation. Owner-only names never
    # enter the shared index or the public metadata returned on other requests.
    candidates = ((local, "本机补录"), (reviewed, "项目收录"))
    for kind in ("中文名", "译名"):
        for label, origin in candidates:
            if label and label.kind == kind and label[:3] == identity:
                if (origin == "项目收录" and label.kind == "中文名"
                        and re.fullmatch(r"https://www\.wikidata\.org/wiki/Q[1-9][0-9]*", label.source)):
                    origin = "维基数据"
                return label, origin
    return None, ""
