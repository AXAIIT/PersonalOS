"""Audit or stage reviewed Traditional Finance identity images without changing mappings."""

import argparse
import hashlib
import io
import json
import os
import re
import stat
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "portal/finance_tradfi_instruments.json"
MANIFEST = ROOT / "portal/finance_official_logos.json"
CANDIDATES = ROOT / "portal/finance_logo_candidates.json"
COMMONS = json.loads((ROOT / "portal/finance_commons_logos.json").read_text(encoding="utf-8"))
MAX_BYTES = 512 * 1024
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"
SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,19}")
DIGEST = re.compile(r"[0-9a-f]{64}")
FRAGMENT = r"#[a-zA-Z_][a-zA-Z_0-9.-]*"
COLOR = r"(?:none|currentColor|#[0-9A-Fa-f]{3,8}|[a-zA-Z]{1,20})"
CSS_RULES = re.compile(r"(?:\.[a-zA-Z_][\w-]*\s*\{\s*(?:(?:fill|stroke)\s*:\s*" + COLOR + r"\s*;\s*)+\}\s*)+")
INLINE_STYLE = re.compile(r"(?:(?:fill|stroke)\s*:\s*" + COLOR + r"\s*;?\s*)+")
TAGS = set("svg g path rect circle ellipse line polyline polygon text tspan defs clipPath mask linearGradient radialGradient stop "
           "title desc style use symbol".split())
SVG_TAGS = {SVG + name for name in TAGS}
ATTRIBUTES = set("id class version viewBox width height preserveAspectRatio x y x1 y1 x2 y2 cx cy r rx ry fx fy fr d "
                 "points transform fill fill-rule fill-opacity stroke stroke-width stroke-opacity stroke-linejoin "
                 "stroke-linecap stroke-miterlimit stroke-dasharray stroke-dashoffset clip-path clip-rule clipPathUnits "
                 "mask maskUnits maskContentUnits gradientUnits gradientTransform spreadMethod stop-color stop-opacity "
                 "font-family font-size font-weight text-anchor dominant-baseline letter-spacing "
                 "offset opacity type role aria-hidden aria-label overflow".split())
# Deliberately narrow; adding another issuer requires a reviewed host and
# exact instrument, not just a DNS suffix match or a guessed URL.
ISSUERS = {
    "AAPL": ("www.apple.com",),
    "NVDA": ("www.nvidia.com",),
    "005930": ("www.samsung.com",),
    "009150": ("www.samsungsem.com",),
    "0700": ("www.tencent.com",),
    "QQQ": ("www.invesco.com",),
    "MRK": ("www.merck.com",),
}
BINANCE_IMAGE_HOST = "bin.bnbstatic.com"
TENCENT_LOCAL = {
    "venue": "HKEX", "group": "港股", "currency": "HKD",
    "issuer": "Tencent Holdings Limited", "kind": "issuer",
    "issuerUrl": "https://www.tencent.com/investors/equity-bond-information/",
    "sourceUrl": "https://www.tencent.com/wp-content/uploads/2022/12/02_Tencent_Vertical-logo.png",
    "rightsUrl": "https://www.tencent.com/newsroom/media-resources/logos/",
    "file": "tradfi-0700-original.png",
    "sha256": "e83f947c3d9a358eea51217f4ece2753cb6eaf379b7b655d81765606a923a78d",
}

MERCK_LOCAL = {
    "venue": "NYSE", "group": "美股", "currency": "USD",
    "issuer": "Merck & Co., Inc.", "kind": "issuer",
    "issuerUrl": "https://www.merck.com/media/company-fact-sheet/",
    "sourceUrl": "https://www.merck.com/wp-content/uploads/sites/124/2020/06/02852_Merck_Logo_Horizontal_TealGrey_RGB.png",
    "rightsUrl": "https://www.merck.com/media/media-library/",
    "file": "tradfi-mrk-original.png",
    "sha256": "61527f57feef6ed006de1ba86a73e63889de45b1b6e87fed76f97c966a047695",
}
FIGMA_LOCAL = {
    "venue": "NYSE", "group": "美股", "currency": "USD",
    "issuer": "Figma, Inc.", "kind": "issuer",
    "issuerUrl": "https://www.sec.gov/Archives/edgar/data/1579878/000162828026070272/fig-20260930.htm",
    "sourceUrl": "https://static.figma.com/uploads/4fbf4d754dbbc027ba1530205f8747cd97d532e5",
    "rightsUrl": "https://www.figma.com/using-the-figma-brand/",
    "file": "tradfi-fig-original.svg",
    "sha256": "9798b710e015c7f3fa6101779e323568d6a5a022651d427021262ce850467b07",
}
FIGMA_ARCHIVE_SHA256 = "79615c11b3a407d978753ce79359a7f1f765cd3332066a61f49ea637031298a0"
FIGMA_MEMBER = "Figma Brand Assets/Figma Icon (Full-color)/Figma Icon (Full-color).svg"
REVIEWED_LOCAL = {"0700": TENCENT_LOCAL, "MRK": MERCK_LOCAL, "FIG": FIGMA_LOCAL}
LOCAL_APPROVAL_BASIS = "owner-approved-local-display-only"
LOCAL_CLASSIFICATIONS = {
    "issuer-site-icon", "issuer-brand-image", "issuer-image-checked-against-filing",
    "provider-ticker-mark", "generated-name-label",
}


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


def official_entry(symbol, row, catalog, *, profile_local=False):
    common = {"venue", "group", "currency", "issuer", "kind", "issuerUrl", "sourceUrl", "sha256", "file"}
    if not isinstance(row, dict) or not all(isinstance(x, str) for x in row.values()):
        raise ValueError("Invalid logo manifest entry")
    local_approved = row.get("kind") == "user-approved-local"
    expected = (common | {"verificationUrl", "approvalBasis", "classification"}
                if local_approved else common | {"rightsUrl"})
    if row.keys() != expected:
        raise ValueError("Invalid logo manifest entry")
    if not SYMBOL.fullmatch(symbol) or symbol not in catalog or not row["issuer"].strip():
        raise ValueError("Unknown listed security")
    identity = catalog[symbol]
    if any(row[field] != identity[field] for field in ("venue", "group", "currency")):
        raise ValueError("Logo and listing identity do not match")
    evidence, image = hostname(row["issuerUrl"]), hostname(row["sourceUrl"])
    if local_approved:
        if (not profile_local or row["approvalBasis"] != LOCAL_APPROVAL_BASIS
                or row["classification"] not in LOCAL_CLASSIFICATIONS):
            raise ValueError("Local display requires the exact owner approval and a clear asset classification")
        hostname(row["verificationUrl"])
    elif row["kind"] == "issuer":
        if symbol != "FIG" and (evidence not in ISSUERS.get(symbol, ()) or image != evidence):
            raise ValueError("Source is not allowlisted for this exact issuer/listing")
        if symbol in REVIEWED_LOCAL and (not profile_local or row != REVIEWED_LOCAL[symbol]):
            raise ValueError("No matching local personal-use approval for this exact issuer image")
    elif row["kind"] == "binance":
        if evidence != "www.binance.com" or image != BINANCE_IMAGE_HOST:
            raise ValueError("Only Binance first-party evidence and asset host are allowed")
    elif row["kind"] == "commons" and profile_local:
        # No arbitrary Wikimedia files, redirects, variants or aggregate pages.
        # Pin the complete exact listing, original URL, rights page and bytes.
        src, rights = urlsplit(row["sourceUrl"]), urlsplit(row["rightsUrl"])
        file = re.fullmatch(r"/wikipedia/commons/[a-f0-9]/[a-f0-9]{2}/([^/]+)", src.path)
        description = re.fullmatch(r"/wiki/File:([^/]+)", rights.path)
        if (row != COMMONS.get(symbol) or evidence in {"commons.wikimedia.org", "upload.wikimedia.org"}
                or image != "upload.wikimedia.org"
                or hostname(row["rightsUrl"]) != "commons.wikimedia.org"
                or not file or not description or src.query or rights.query
                or unquote(file[1]) != unquote(description[1])):
            raise ValueError("No matching local Commons approval for this exact listing and image")
    else:
        raise ValueError("Unknown official source type")
    # A separate recorded rights decision is required. The origin link and
    # a hash alone prove neither permission nor a sponsorship relationship.
    if not local_approved and (not hostname(row["rightsUrl"])
                               or row["rightsUrl"] in {row["issuerUrl"], row["sourceUrl"]}):
        raise ValueError("Record separate rights evidence before approving a logo")
    if not DIGEST.fullmatch(row["sha256"]):
        raise ValueError("Missing reviewed SHA-256 of original bytes")
    suffix = "local" if local_approved else "original"
    if not re.fullmatch(r"tradfi-" + re.escape(symbol.lower()) + r"-" + suffix + r"\.(?:svg|png|jpg|gif)", row["file"]):
        raise ValueError("Invalid reviewed filename")


def read_regular_file(path, limit):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Not a regular file")
    # O_NOFOLLOW also protects the last path component if it is exchanged
    # before open. O_NONBLOCK avoids waiting on a replaced named pipe.
    def opener(filename, flags):
        return os.open(filename, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))

    with open(path, "rb", opener=opener) as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Not a regular file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input exceeds size limit")
    return data


def unique_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate key in approved logo manifest")
        value[key] = item
    return value


def read_manifest(path):
    try:
        values = json.loads(read_regular_file(path, MAX_MANIFEST_BYTES), object_pairs_hook=unique_keys)
    except RecursionError as error:
        raise ValueError("Too many nested values in approved logo manifest") from error
    if not isinstance(values, dict):
        raise ValueError("Logo manifest must map listing codes to approved originals")
    return values


def inspect_image(content, *, max_dimension=2048):
    if not content or len(content) > MAX_BYTES:
        raise ValueError("Unsupported image size")
    if (content.startswith(b"\x89PNG\r\n\x1a\n") or content.startswith(b"\xff\xd8\xff")
            or content.startswith((b"GIF87a", b"GIF89a"))):
        try:
            with Image.open(io.BytesIO(content)) as image:
                if (image.format not in {"PNG", "JPEG", "GIF"}
                        or not 1 <= image.width <= max_dimension or not 1 <= image.height <= max_dimension
                        or getattr(image, "is_animated", False) or getattr(image, "n_frames", 1) != 1):
                    raise ValueError("Unsupported raster logo")
                ext = {"PNG": "png", "JPEG": "jpg", "GIF": "gif"}[image.format]
                image.verify()
        except (Image.DecompressionBombError, SyntaxError) as error:
            raise ValueError("Unsupported raster logo") from error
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
            elif attr == "style" and INLINE_STYLE.fullmatch(value.strip()):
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


def figma_image(archive):
    # The brand bundle is pinned before opening it. Never extract member paths
    # to disk; read only the single expected SVG with a hard byte limit.
    if len(archive) > MAX_BYTES or hashlib.sha256(archive).hexdigest() != FIGMA_ARCHIVE_SHA256:
        raise ValueError("Figma brand bundle changed since review")
    try:
        with ZipFile(io.BytesIO(archive)) as pack:
            matches = [entry for entry in pack.infolist() if entry.filename == FIGMA_MEMBER]
            if len(matches) != 1 or not 0 < matches[0].file_size <= MAX_BYTES:
                raise ValueError("Missing or invalid Figma brand icon")
            with pack.open(matches[0]) as source:
                return source.read(MAX_BYTES + 1)
    except (BadZipFile, RuntimeError) as error:
        raise ValueError("Invalid Figma brand bundle") from error


def download_figma():
    with build_opener(NoRedirect()).open(Request(FIGMA_LOCAL["sourceUrl"], headers={
        "User-Agent": "PersonalOS reviewed logo import/1.0",
        "Accept": "application/zip, application/octet-stream",
    }), timeout=10) as response:
        if response.headers.get_content_type() not in {"application/zip", "application/octet-stream", "application/x-zip-compressed"}:
            raise ValueError("Figma did not return the official archive")
        return figma_image(response.read(MAX_BYTES + 1))


def verify_bytes(row, content):
    if hashlib.sha256(content).hexdigest() != row["sha256"]:
        raise ValueError("Logo bytes changed since review")
    ext = inspect_image(content, max_dimension=3072 if row == MERCK_LOCAL else 2048)
    if Path(row["file"]).suffix != "." + ext:
        raise ValueError("Logo type differs from reviewed filename")
    return ext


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
            verify_bytes(row, content)
            name = row["file"]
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
        result = stage(read_manifest(args.manifest),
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
