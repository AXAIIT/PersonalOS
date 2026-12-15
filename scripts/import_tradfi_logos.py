"""Audit or stage reviewed, exact Traditional Finance logos without changing mappings."""

import argparse
import hashlib
import io
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "portal/finance_tradfi_instruments.json"
MANIFEST = ROOT / "portal/finance_official_logos.json"
CANDIDATES = ROOT / "portal/finance_logo_candidates.json"
MAX_BYTES = 512 * 1024
SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"
SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,19}")
DIGEST = re.compile(r"[0-9a-f]{64}")
FRAGMENT = r"#[a-zA-Z_][a-zA-Z_0-9.-]*"
COLOR = r"(?:none|currentColor|#[0-9A-Fa-f]{3,8}|[a-zA-Z]{1,20})"
CSS_RULES = re.compile(r"(?:\.[a-zA-Z_][\w-]*\s*\{\s*(?:(?:fill|stroke)\s*:\s*" + COLOR + r"\s*;\s*)+\}\s*)+")
TAGS = set("svg g path rect circle ellipse line polyline polygon defs clipPath mask linearGradient radialGradient stop "
           "title desc style use symbol".split())
SVG_TAGS = {SVG + name for name in TAGS}
ATTRIBUTES = set("id class version viewBox width height preserveAspectRatio x y x1 y1 x2 y2 cx cy r rx ry fx fy fr d "
                 "points transform fill fill-rule fill-opacity stroke stroke-width stroke-opacity stroke-linejoin "
                 "stroke-linecap stroke-miterlimit stroke-dasharray stroke-dashoffset clip-path clip-rule clipPathUnits "
                 "mask maskUnits maskContentUnits gradientUnits gradientTransform spreadMethod stop-color stop-opacity "
                 "offset opacity type role aria-hidden aria-label overflow".split())
# Deliberately narrow; adding another issuer requires a reviewed host and
# exact instrument, not just a DNS suffix match or a guessed URL.
ISSUERS = {
    "AAPL": ("www.apple.com",),
    "NVDA": ("www.nvidia.com",),
    "005930": ("www.samsung.com",),
    "009150": ("www.samsungsem.com",),
    "QQQ": ("www.invesco.com",),
}
BINANCE_IMAGE_HOST = "bin.bnbstatic.com"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def hostname(url):
    if not isinstance(url, str) or not re.fullmatch(r"[\x21-\x7e]{1,2000}", url) or "\\" in url:
        raise ValueError("Invalid evidence URL")
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.port is not None
            or parts.netloc != parts.hostname or parts.fragment or not parts.path.startswith("/")):
        raise ValueError("Only exact HTTPS hosts with no credentials, custom port or fragments are allowed")
    return parts.hostname


def official_entry(symbol, row, catalog):
    expected = {"venue", "group", "currency", "issuer", "kind", "issuerUrl", "sourceUrl", "sha256", "file", "rightsUrl"}
    if not isinstance(row, dict) or row.keys() != expected or not all(isinstance(x, str) for x in row.values()):
        raise ValueError("Invalid logo manifest entry")
    if not SYMBOL.fullmatch(symbol) or symbol not in catalog or not row["issuer"].strip():
        raise ValueError("Unknown listed security")
    identity = catalog[symbol]
    if any(row[field] != identity[field] for field in ("venue", "group", "currency")):
        raise ValueError("Logo and listing identity do not match")
    evidence, image = hostname(row["issuerUrl"]), hostname(row["sourceUrl"])
    if row["kind"] == "issuer":
        if evidence not in ISSUERS.get(symbol, ()) or image != evidence:
            raise ValueError("Source is not allowlisted for this exact issuer/listing")
    elif row["kind"] == "binance":
        if evidence != "www.binance.com" or image != BINANCE_IMAGE_HOST:
            raise ValueError("Only Binance first-party evidence and asset host are allowed")
    else:
        raise ValueError("Unknown official source type")
    # A separate recorded rights decision is required. The origin link and
    # a hash alone prove neither permission nor a sponsorship relationship.
    if not hostname(row["rightsUrl"]) or row["rightsUrl"] in {row["issuerUrl"], row["sourceUrl"]}:
        raise ValueError("Record separate rights evidence before approving a logo")
    if not DIGEST.fullmatch(row["sha256"]):
        raise ValueError("Missing reviewed SHA-256 of original bytes")
    if not re.fullmatch(r"tradfi-" + re.escape(symbol.lower()) + r"-original\.(?:svg|png|jpg)", row["file"]):
        raise ValueError("Invalid reviewed filename")


def inspect_image(content):
    if not content or len(content) > MAX_BYTES:
        raise ValueError("Unsupported image size")
    if content.startswith(b"\x89PNG\r\n\x1a\n") or content.startswith(b"\xff\xd8\xff"):
        with Image.open(io.BytesIO(content)) as image:
            if (image.format not in {"PNG", "JPEG"} or not 1 <= image.width <= 2048 or not 1 <= image.height <= 2048
                    or getattr(image, "is_animated", False)):
                raise ValueError("Unsupported raster logo")
            ext = "png" if image.format == "PNG" else "jpg"
            image.verify()
        return ext
    try:
        source = content.decode("utf-8-sig")
        source = re.sub(r"^\s*<\?xml [^<>?]*\?>", "", source, count=1)
        if "<?" in source or "<!DOCTYPE" in source or "<!ENTITY" in source:
            raise ValueError("SVG document directives are not allowed")
        root = ET.fromstring(source)
    except (UnicodeError, ET.ParseError) as error:
        raise ValueError("Unsupported image format") from error
    if root.tag != SVG + "svg" or not (root.get("viewBox") or (root.get("height") and root.get("width"))):
        raise ValueError("Not a sized SVG")
    for count, element in enumerate(root.iter(), 1):
        if count > 2500 or element.tag not in SVG_TAGS:
            raise ValueError("Unsupported SVG element")
        if element.tag == SVG + "style" and (len(element) or not CSS_RULES.fullmatch((element.text or "").strip())):
            raise ValueError("Only plain class-based SVG fill and stroke styles are allowed")
        for attr, value in element.attrib.items():
            if attr in {"href", XLINK}:
                if element.tag != SVG + "use" or not re.fullmatch(FRAGMENT, value):
                    raise ValueError("SVG external references are not allowed")
            elif attr == "style" and element.tag == SVG + "mask" and value.strip() in {"mask-type:luminance", "mask-type:alpha"}:
                continue
            elif (attr not in ATTRIBUTES or "\\" in value or "@" in value
                  or ("url" in value.lower() and not re.fullmatch(r"url\(" + FRAGMENT + r"\)", value))):
                raise ValueError("Unsupported SVG attribute")
    return "svg"


def download(url):
    with build_opener(NoRedirect()).open(Request(url, headers={
        "User-Agent": "PersonalOS reviewed logo import/1.0",
        "Accept": "image/png, image/jpeg, image/svg+xml",
    }), timeout=10) as response:
        if response.headers.get_content_type() not in {"image/png", "image/jpeg", "image/svg+xml"}:
            raise ValueError("The publisher did not return a supported image")
        return response.read(MAX_BYTES + 1)


def stage(manifest, catalog, output=None):
    if not isinstance(manifest, dict):
        raise ValueError("Logo manifest must map listing codes to approved originals")
    for symbol, row in manifest.items():
        official_entry(symbol, row, catalog)
    report = {"reviewed": sorted(manifest), "unresolved": sorted(catalog.keys() - manifest.keys())}
    if output is None:
        return report
    output.mkdir(parents=True, exist_ok=True)
    report["mapping"] = {}
    report["failed"] = []
    for symbol, row in manifest.items():
        try:
            content = download(row["sourceUrl"])
            if hashlib.sha256(content).hexdigest() != row["sha256"]:
                raise ValueError("Logo bytes changed since review")
            ext = inspect_image(content)
            name = row["file"]
            if Path(name).suffix != "." + ext:
                raise ValueError("Logo type differs from reviewed filename")
            path = output / name
            if not path.exists():
                with path.open("xb") as handle:
                    handle.write(content)
            elif path.is_symlink() or path.read_bytes() != content:
                raise ValueError("Output conflict; use a clean staging directory")
            report["mapping"][symbol] = name
        except (OSError, ValueError) as error:
            report["failed"].append({"symbol": symbol, "reason": str(error)})
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--candidates", type=Path, default=CANDIDATES)
    parser.add_argument("--stage", type=Path, help="Fetch reviewed bytes into this staging directory")
    args = parser.parse_args(argv)
    try:
        result = stage(json.loads(args.manifest.read_text(encoding="utf-8")),
                       json.loads(args.catalog.read_text(encoding="utf-8")), args.stage)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    try:
        pending = json.loads(args.candidates.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    result["rightsPending"] = {symbol: entry for symbol, entry in pending.items() if symbol in result["unresolved"]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
