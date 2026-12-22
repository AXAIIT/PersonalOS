"""Profile-local, hash-pinned finance identity images. Never proxy a publisher at runtime."""

from django.conf import settings
from scripts.import_tradfi_logos import FIGMA_LOCAL, MERCK_LOCAL, MAX_BYTES, official_entry, read_manifest, read_regular_file, verify_bytes


MIME = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "gif": "image/gif"}


def approved_root():
    return settings.DATA_ROOT / "tradfi-official-logos"


def local_profile():
    return settings.PROFILE in {"local", "test"} and not settings.HTTPS_HOST


def local_manifest(catalog, *, symbol=None):
    if not local_profile():
        return {}
    root = approved_root()
    try:
        if root.is_symlink() or root.is_junction():
            return {}
        values = read_manifest(root / "approved.json")
    except (OSError, ValueError):
        return {}
    valid = {}
    if symbol is not None:
        values = {symbol: values[symbol]} if symbol in values else {}
    for code, row in values.items():
        try:
            official_entry(code, row, catalog, profile_local=True)
            image = root / row["file"]
            if image.is_file() and not image.is_symlink():
                valid[code] = row
        except (TypeError, ValueError):
            continue
    return valid


def image_data(symbol, catalog):
    row = local_manifest(catalog, symbol=symbol).get(symbol)
    if row is None:
        return None
    try:
        binary = read_regular_file(approved_root() / row["file"], MAX_BYTES)
        kind = verify_bytes(row, binary)
    except (OSError, ValueError):
        return None
    return binary, MIME[kind]
