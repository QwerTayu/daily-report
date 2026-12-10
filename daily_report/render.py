"""カードの HTML を PNG にする。Playwright（Chromium）を使う。

    uv run --with playwright python -m playwright install chromium   # 初めてのときだけ
"""

from __future__ import annotations

from pathlib import Path


def to_png(html_path: Path, png_path: Path, scale: int = 2) -> None:
    from playwright.sync_api import sync_playwright  # 入っていないときに、ほかの機能を止めないため

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 600, "height": 800}, device_scale_factor=scale)
        page.goto(html_path.resolve().as_uri())
        page.wait_for_selector("body[data-ready='1']", timeout=15000)
        # 透明は使わない（Slack では透明の所が黒く出る）。端の半端な行も、ページの地の色で塗る
        page.locator(".card").screenshot(path=str(png_path), omit_background=False)
        browser.close()
