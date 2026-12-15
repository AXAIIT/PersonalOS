"""Desktop and phone acceptance for the DCA history metrics.

Optional development dependency: Playwright + Chromium. Run against a disposable
PersonalOS test profile, using environment variables for the test owner login.
"""

import argparse
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


STRATEGY = "/finance/strategy/dollar-cost-averaging/"
EDITOR = "/admin/edit/01b79b88-55f2-570a-8125-61c73fb8dee8/"
LABELS = ["累计投入", "账户市值", "定投累计收益", "一次性买入收益",
          "指数收盘点位", "定投平均成本", "亏损月份", "最低账面收益"]


def metrics(container):
    return container.locator("[data-history-metrics]")


def assert_grid(grid, width, *, context, want_columns=None):
    expect(grid).to_be_visible()
    assert grid.locator("dt").all_text_contents() == LABELS
    assert all(value.strip() for value in grid.locator("dd").all_text_contents())
    state = grid.evaluate(r"""grid => {
      const boxes = [...grid.children].map(node => node.getBoundingClientRect());
      return {
        columns: new Set(boxes.map(box => box.left)).size,
        rows: new Set(boxes.map(box => box.top)).size,
        available: grid.clientWidth,
        paneWidth: grid.ownerDocument.documentElement.clientWidth,
        pageWidth: grid.ownerDocument.documentElement.scrollWidth,
        wrappedNumbers: [...grid.querySelectorAll("dd")].flatMap(el => {
          const text = el.firstChild;
          const value = text?.textContent.trim().split(/\s+/)[0];
          if (!value) return [];
          const range = grid.ownerDocument.createRange();
          range.setStart(text, 0);
          range.setEnd(text, value.length);
          return range.getClientRects().length > 1 ? [value] : [];
        }),
        overflows: [grid, ...grid.querySelectorAll("div, dt, dd")].filter(el =>
          el.scrollWidth > el.clientWidth + 1).map(el => el.textContent.trim()),
      };
    }""")
    if want_columns is not None:
        assert state["columns"] == want_columns, (context, width, state)
    assert state["rows"] * state["columns"] == len(LABELS), state
    assert state["pageWidth"] <= state["paneWidth"] + 1 and not state["overflows"], state
    assert not state["wrappedNumbers"], state
    print(context, width, state)
    return state


def screenshot(page, grid, directory, name):
    if directory is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    if "split" in name:
        # Scroll the left article until the end of this widget is visible.
        # The normal follower then positions the iframe beside the left gap.
        page.evaluate("""async () => {
          const block = document.querySelector('.rich-surface [data-strategy-component="dca-history"]');
          window.scrollBy({top: block.getBoundingClientRect().bottom - innerHeight * 0.6, behavior: "instant"});
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        expect(grid).to_be_in_viewport()
        page.screenshot(path=directory / f"{name}.png")
    else:
        grid.evaluate("element => element.scrollIntoView({block: 'center'})")
        grid.screenshot(path=directory / f"{name}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8781")
    parser.add_argument("--chromium", help="Optional custom Chromium executable")
    parser.add_argument("--capture", type=Path, help="Directory for captured metrics")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        hidden = browser.new_page(java_script_enabled=False)
        hidden.goto(base + STRATEGY)
        expect(metrics(hidden)).to_be_hidden()
        hidden.close()
        page = browser.new_page(viewport={"width": 1920, "height": 1050})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base + "/finance/strategy/")
        page.locator(f'a[href="{STRATEGY}"]').first.click()
        for width in (1920, 1440, 390, 320):
            page.set_viewport_size({"width": width, "height": 1050})
            assert_grid(metrics(page), width, context="public",
                                want_columns={1920: 8, 1440: 8, 390: 4, 320: 2}[width])
            screenshot(page, metrics(page), args.capture, f"dca-kpi-public-{width}")
        # Full-history returns are longer than the default case. Keep all
        # seven indexes readable even in the compact four-column phone grid.
        page.set_viewport_size({"width": 390, "height": 1050})
        index = page.locator("[data-history-index]")
        for symbol in index.locator("option").evaluate_all("(options) => options.map(o => o.value)"):
            index.select_option(symbol)
            assert_grid(metrics(page), 390, context=symbol, want_columns=4)
        page.set_viewport_size({"width": 320, "height": 1050})
        expect(page.locator("[data-history-principal]")).not_to_have_text("")
        previous = page.locator("[data-history-principal]").inner_text()
        page.locator("[data-history-time]").focus()
        page.keyboard.press("Home")
        expect(page.locator("[data-history-principal]")).not_to_have_text(previous)

        username = os.environ.get("PERSONALOS_TEST_OWNER")
        password = os.environ.get("PERSONALOS_TEST_PASSWORD")
        if username and password:
            page.set_viewport_size({"width": 1440, "height": 1050})
            page.goto(base + EDITOR)
            if "/admin/login/" in page.url:
                page.locator('[name="username"]').fill(username)
                page.locator('[name="password"]').fill(password)
                page.locator('button[type="submit"]').click()
            page.wait_for_url(base + EDITOR)
            page.locator('[data-editor-view="split"]').click()
            frame = page.frame_locator(".rich-preview-frame")
            assert_grid(metrics(frame), 1440, context="split", want_columns=4)
            before = page.locator("#id_body").input_value()
            blank = page.locator('.strategy-component-card[data-strategy-component="dca-history"]')
            widget = frame.locator('[data-preview-component-id="dca-history"]')
            expect(blank.locator(".strategy-component-heading")).to_be_hidden()
            assert abs(blank.bounding_box()["height"] - widget.bounding_box()["height"]) < 1
            assert page.locator("#id_body").input_value() == before
            screenshot(page, metrics(frame), args.capture, "dca-kpi-split-1440")
            page.locator('[data-editor-view="preview"]').click()
            assert_grid(metrics(frame), 1440, context="preview")
        else:
            print("Editor tests skipped: set PERSONALOS_TEST_OWNER and PERSONALOS_TEST_PASSWORD.")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
