"""Optional Playwright smoke check for an isolated, running PersonalOS test profile.

  python scripts/check_tradfi_catalog.py --base-url http://127.0.0.1:8781
Use --capture <directory> for actual page screenshots. No account or API key required.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


API = "/finance/api/v1/"
BOARD = "/finance/?market=tradfi"
FAVORITES = "personalos.finance.favorites.tradfi"
HIDDEN = {"005930", "069500", "300308", "SAMSUNGUSDT", "KODEX200USDT",
          "ZHONGJIB", "AAPLB", "STXB", "AAPLUSDT", "CL", "EURUSD"}


def public_catalog(request):
    health = request.get("/health/").json()
    assert health["service"] == "PersonalOS" and health["profile"] == "test", health.get("profile")
    response = request.get(API + "markets/?market=tradfi")
    assert response.status == 200
    payload = response.json()
    pairs = payload["catalog"]["data"]
    assert set(payload["ticker"]["data"]) <= set(pairs)
    assert request.get(API + "markets/?market=tradfi&catalog=1").json()["catalog"]["data"] == pairs
    assert not HIDDEN.intersection(pairs), HIDDEN.intersection(pairs)
    assert not [code for code, pair in pairs.items() if pair.get("assetType") in {"stock", "etf"}
                and pair["currency"] not in {"USD", "HKD"}]
    for code, kind, venue in (("AAPL", "stock", "NASDAQ"), ("QQQ", "etf", "NASDAQ"),
                              ("GLDM", "etf", "NYSE Arca")):
        pair = pairs[code]
        assert (pair["symbol"], pair["assetType"], pair["venue"], pair["currency"]) == (code, kind, venue, "USD")
    assert "BINANCE_STOCKS_CATALOG_KEY" not in response.text()
    assert "APCA_API_SECRET_KEY" not in response.text()
    # De-listing removes discovery, not access to saved historical links.
    old = request.get("/finance/market/tradfi/SAMSUNGUSDT/", max_redirects=0)
    assert old.status in {301, 302} and old.headers["location"] == "/finance/market/tradfi/005930/"
    assert request.get(old.headers["location"]).status == 200
    print("Catalog:", len(pairs), "items;", sum(p["assetType"] == "stock" for p in pairs.values()),
          "stocks;", sum(p["assetType"] == "etf" for p in pairs.values()), "ETFs")
    return pairs


def verify_layout(browser, base, pairs, width, capture):
    phone = width < 500
    page = browser.new_page(viewport={"width": width, "height": 850 if phone else 1000},
                            is_mobile=phone, has_touch=phone, base_url=base)
    page.set_default_timeout(8000)
    errors = []
    calls = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda req: calls.append(req.url))
    page.add_init_script(
        f"""if (!localStorage.getItem({json.dumps(FAVORITES)}))
           localStorage.setItem({json.dumps(FAVORITES)}, JSON.stringify(["AAPLUSDT","005930","SAMSUNGUSDT","STXB"]));"""
    )
    page.goto(BOARD)
    expect(page.locator("[data-list-count]")).to_contain_text(str(len(pairs)) + " 个标的")
    expect(page.locator("[data-status]")).to_contain_text(f"收录 {len(pairs)} 个标的")
    expect(page.locator("[data-status]")).to_contain_text("币安")
    status = page.locator("[data-status]").inner_text()
    assert "名单未全量核验" in status or "非实时交易状态" in status
    assert "币安已上架" not in page.locator("body").inner_text()
    selected = page.locator("[data-finance]").get_attribute("data-symbol")
    if not selected:
        selected = page.locator("[data-pair-title]").inner_text().split("（")[0].strip()
    assert selected in pairs, selected
    assert set(json.loads(page.locator("#finance-original-aliases").text_content()).values()) <= set(pairs)
    assert set(json.loads(page.locator("#finance-asset-logos").text_content())) <= set(pairs)
    groups = set(page.locator("select[data-asset] option").all_text_contents()) - {"全部"}
    assert groups == {p["group"] for p in pairs.values()}, groups
    find = page.locator("[data-search]")
    only = page.locator("[data-only-favorites]")
    if capture:
        expect(page.locator("[data-watch-status]")).not_to_contain_text("正在读取")
        page.screenshot(path=capture / f"tradfi-overview-{width}.png")
    page.get_by_text("仅自选", exact=True).click()
    expect(only).to_be_checked()
    expect(page.locator("[data-markets] a")).to_have_count(1)
    expect(page.locator("[data-markets] a")).to_have_attribute("href", "/finance/market/tradfi/AAPL/")
    assert "005930" in page.evaluate("key => JSON.parse(localStorage.getItem(key))", FAVORITES)
    page.get_by_text("仅自选", exact=True).click()
    for term in ("005930", "069500", "ZHONGJIB", "STXB"):
        find.fill(term)
        expect(page.locator("[data-markets] a")).to_have_count(0)
    page.locator("select[data-asset]").select_option(label="ETF")
    find.fill("AAPL")
    expect(page.locator("[data-markets] a")).to_have_count(0)
    code = "GLDM" if selected != "GLDM" else "QQQ"
    find.fill(code)
    link = page.locator(f'[data-markets] a[href="/finance/market/tradfi/{code}/"]')
    link.click()
    expect(page.locator("[data-pair-title]")).to_contain_text(code)
    expect(page.locator("[data-period-label]")).to_have_text("1日")
    expect(page.locator("[data-watch-status]")).not_to_contain_text("正在读取")
    assert page.url.endswith(BOARD)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if capture:
        if phone:
            page.locator(".finance-summary").evaluate(
                'e => e.scrollIntoView({block:"start",behavior:"instant"})')
        page.screenshot(path=capture / f"tradfi-{width}.png")
    link.click()
    page.wait_for_url(base + f"/finance/market/tradfi/{code}/")
    expect(page.locator("[data-pair-title]")).to_contain_text(code)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert all(urlsplit(u).netloc == urlsplit(base).netloc for u in calls
               if urlsplit(u).scheme in {"http", "https"}), "Unexpected non-local request"
    assert not any("/asset-logos/tradfi-" in u or "api.binance.com/" in u for u in calls)
    assert all(urlsplit(u).path.split("/")[-2] in {selected, code}
               for u in calls if API + "market/tradfi/" in u)
    assert not errors, errors
    print(width, "px: aliases, favorites, search, asset filter, selection, detail, no overflow or mass quotes")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8781")
    parser.add_argument("--chromium")
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    url = urlsplit(base)
    if (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or url.username or url.password or url.query or url.fragment or url.path):
        parser.error("Use a loopback test-profile URL without path or credentials.")
    if args.capture:
        args.capture.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as playwright:
        request = playwright.request.new_context(base_url=base)
        pairs = public_catalog(request)
        request.dispose()
        browser = playwright.chromium.launch(executable_path=args.chromium)
        for width in (1440, 390, 320):
            verify_layout(browser, base, pairs, width, args.capture)
        browser.close()


if __name__ == "__main__":
    main()
