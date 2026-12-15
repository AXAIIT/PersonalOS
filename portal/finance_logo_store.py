"""Profile-local, hash-pinned issuer images. Never proxy a publisher at runtime."""

import hashlib
import json
from pathlib import Path

from django.conf import settings
from scripts.import_tradfi_logos import MAX_BYTES, inspect_image, official_entry

from .finance_tradfi import INSTRUMENTS


MIME = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg"}


def approved_root():
    return settings.DATA_ROOT / "tradfi-official-logos"


def local_manifest():
    root = approved_root()
    try:
        # Don't serve files through a symlink or a hand-edited traversal path.
        path = root / "approved.json"
        if root.is_symlink() or path.is_symlink():
            return {}
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return {}
        values = json.loads(raw)
    except (OSError, ValueError):
        return {}
    if not isinstance(values, dict):
        return {}
    valid = {}
    for symbol, row in values.items():
        try:
            official_entry(symbol, row, INSTRUMENTS)
            image = root / row["file"]
            if image.is_file() and not image.is_symlink():
                valid[symbol] = row
        except (TypeError, ValueError):
            continue
    return valid


def image_data(symbol):
    row = local_manifest().get(symbol)
    if row is None:
        return None
    try:
        with (approved_root() / row["file"]).open("rb") as stream:
            binary = stream.read(MAX_BYTES + 1)
        if len(binary) > MAX_BYTES or hashlib.sha256(binary).hexdigest() != row["sha256"]:
            return None
        kind = inspect_image(binary)
        if Path(row["file"]).suffix != "." + kind:
            return None
    except (OSError, ValueError):
        return None
    return binary, MIME[kind]
