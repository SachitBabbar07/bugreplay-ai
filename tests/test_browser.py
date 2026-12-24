import json
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from apps.shop.cart import Build
from apps.shop.server import live_shop
from bugreplay.__main__ import run_panel
from bugreplay.browser import measure
from bugreplay.verification import Check, Verdict

pytestmark = pytest.mark.browser


def test_cart_panel_and_report(tmp_path: Path):
    folder = tmp_path / "evidence"
    assert run_panel(folder)
    data = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    expected = {
        "original": [
            (5_100_000, Check.FAIL, Verdict.REPRODUCED),
            (5_200_000, Check.FAIL, Verdict.REPRODUCED),
        ],
        "partial": [
            (5_000_000, Check.PASS, Verdict.NOT_REPRODUCED),
            (5_100_000, Check.FAIL, Verdict.INCONCLUSIVE),
        ],
        "reference": [(5_000_000, Check.PASS, Verdict.NOT_REPRODUCED)] * 2,
        "alternative": [(5_000_000, Check.PASS, Verdict.NOT_REPRODUCED)] * 2,
    }
    assert data["builds"].keys() == expected.keys()
    for name, results in data["builds"].items():
        assert len(results) == 2
        for qty, result in enumerate(results, start=1):
            actual, check, verdict = expected[name][qty - 1]
            assert result["before"]["subtotal_paise"] == 5_000_000 + 100_000 * qty
            assert result["after"]["subtotal_paise"] == actual
            assert result["assessment"]["expected_paise"] == 5_000_000
            assert result["assessment"]["check"] == check
            assert result["assessment"]["verdict"] == verdict
            assert result["events"][-2]["action"] == "Remove Arc Mouse"
            assert result["events"][-2]["http_status"] == 200
            assert result["frames"] == ["before.png", "after.png"]
            for frame in result["frames"]:
                assert (folder / f"{name}-{qty}" / frame).stat().st_size > 0

    with sync_playwright() as pw:
        browser = pw.chromium.launch(chromium_sandbox=True)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 820})
            page.goto((folder / "index.html").as_uri())
            expect(page.get_by_role("heading", level=1)).to_contain_text("Partial fix passes")
            expect(page.locator("summary")).to_have_count(8)
            page.locator("summary").nth(5).click()
            expect(page.locator("details[open]")).to_contain_text("Different discrepancy")
            assert page.locator("details[open] img").evaluate_all(
                "(images) => images.map(im => im.naturalWidth)"
            ) == [1200, 1200]
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        finally:
            browser.close()


def test_missing_control_is_execution_failure(tmp_path, monkeypatch):
    from apps.shop import server

    assets = tmp_path / "assets"
    assets.mkdir()
    for filename in ("index.html", "shop.css", "shop.js"):
        source = (server.STATIC / filename).read_text(encoding="utf-8")
        if filename == "shop.js":
            source = source.replace('control("Remove"', 'control("Discard"')
        (assets / filename).write_text(source, encoding="utf-8")
    monkeypatch.setattr(server, "STATIC", assets)
    with sync_playwright() as pw, live_shop(Build.ORIGINAL) as origin:
        leg = measure(pw, origin, 1, tmp_path / "missing")
    assert leg.before is not None
    assert leg.after is None
    assert leg.assessment.verdict == Verdict.EXECUTION_FAILED
    assert leg.assessment.check == Check.UNVERIFIED
