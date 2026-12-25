import json
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from apps.shop.cart import Build
from apps.shop.server import live_shop
from bugreplay.__main__ import run_panel
from bugreplay.browser import measure
from bugreplay.plan import parse_plan, removal_plan
from bugreplay.verification import Check, Verdict

pytestmark = pytest.mark.browser


def test_cart_panel_and_report(tmp_path: Path):
    folder = tmp_path / "evidence"
    assert run_panel(folder)
    data = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    assert len(data["plans"]) == 2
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
            plan = removal_plan(qty)
            assert result["plan_digest"] == plan.digest
            assert result["stopped_at_step"] is None
            assert data["plans"][plan.digest] == plan.model_dump(mode="json")
            assert [step["step"] for step in result["events"]] == list(
                range(1, len(plan.steps) + 1)
            )
            assert result["events"][-3]["action"] == "Remove Arc Mouse"
            assert result["events"][-3]["http_status"] == 200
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


def _patch_shop(tmp_path, monkeypatch, original, replacement):
    from apps.shop import server

    assets = tmp_path / "assets"
    assets.mkdir()
    for filename in ("index.html", "shop.css", "shop.js"):
        source = (server.STATIC / filename).read_text(encoding="utf-8")
        if filename == "shop.js":
            assert original in source
            source = source.replace(original, replacement)
        (assets / filename).write_text(source, encoding="utf-8")
    monkeypatch.setattr(server, "STATIC", assets)


@pytest.mark.parametrize("matches", [0, 2])
def test_require_unique_removal_control(tmp_path, monkeypatch, matches):
    if matches == 0:
        _patch_shop(tmp_path, monkeypatch, 'control("Remove"', 'control("Discard"')
    else:
        _patch_shop(
            tmp_path,
            monkeypatch,
            "row.append(top, controls);",
            "row.append(top, controls, controls.lastChild.cloneNode(true));",
        )
    with sync_playwright() as pw, live_shop(Build.ORIGINAL) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.before is not None
    assert leg.after is None
    assert leg.assessment.verdict == Verdict.EXECUTION_FAILED
    assert leg.assessment.check == Check.UNVERIFIED
    assert f"found {matches}" in leg.assessment.reason
    assert leg.stopped_at_step == 5
    assert not any(e.action == "Remove Arc Mouse" for e in leg.events)


def test_ordered_plan_drives_browser_even_when_frames_are_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr("bugreplay.browser.FRAME_BUDGET_BYTES", 1)
    proposal = removal_plan(3).model_dump(mode="json")
    proposal["steps"][1:3] = reversed(proposal["steps"][1:3])
    plan = parse_plan(json.dumps(proposal).encode())
    with sync_playwright() as pw, live_shop(Build.PARTIAL) as binding:
        leg = measure(pw, binding, plan, tmp_path / "leg")
    assert leg.events[1].action == "Add Arc Mouse"
    assert leg.events[2].action == "Add Field Laptop"
    assert leg.before.subtotal_paise == 5_300_000
    assert leg.after.subtotal_paise == 5_200_000
    assert leg.assessment.check == Check.FAIL
    assert leg.assessment.verdict == Verdict.INCONCLUSIVE
    assert leg.frame_bytes == 0 and not leg.frames
    assert len(leg.warnings) == 2
    assert not list((tmp_path / "leg").iterdir())


@pytest.mark.parametrize(
    "unexpected",
    [
        'await fetch("/catalog?extra=1").catch(() => {});',
        'await fetch("/cart", { method: "POST" }).catch(() => {});',
        'await fetch("/unregistered").catch(() => {});',
    ],
)
def test_unexpected_fetch_stops_the_journey(tmp_path, monkeypatch, unexpected):
    _patch_shop(tmp_path, monkeypatch, "render(0);", unexpected + "\n  render(0);")
    with sync_playwright() as pw, live_shop(Build.ORIGINAL) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.assessment.verdict == Verdict.EXECUTION_FAILED
    assert leg.assessment.check == Check.UNVERIFIED
    assert "Blocked" in leg.assessment.reason
    assert leg.before is None and leg.after is None
    assert not leg.events


def test_click_cannot_authorize_a_different_mutation(tmp_path, monkeypatch):
    _patch_shop(
        tmp_path,
        monkeypatch,
        "JSON.stringify({ action, sku, items })",
        'JSON.stringify({ action, sku: "mouse", items })',
    )
    with sync_playwright() as pw, live_shop(Build.REFERENCE) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.assessment.verdict == Verdict.EXECUTION_FAILED
    assert leg.assessment.check == Check.UNVERIFIED
    assert "Blocked" in leg.assessment.reason
    assert leg.stopped_at_step == 2


def test_redirect_does_not_reach_second_local_shop(tmp_path, monkeypatch):
    from fastapi.responses import RedirectResponse

    from apps.shop import server

    create_shop = server.create_shop
    reached = []

    def observer(build):
        app = create_shop(build)

        @app.get("/target")
        def target():
            reached.append(True)
            return {}

        return app

    monkeypatch.setattr(server, "create_shop", observer)
    with live_shop(Build.REFERENCE) as other:
        destination = server.require_live_origin(other) + "/target"

        def redirecting_shop(build):
            app = create_shop(build)

            @app.middleware("http")
            async def redirect(request, call_next):
                return RedirectResponse(destination)

            return app

        monkeypatch.setattr(server, "create_shop", redirecting_shop)
        with sync_playwright() as pw, live_shop(Build.ORIGINAL) as binding:
            leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert not reached
    assert leg.assessment.verdict == Verdict.EXECUTION_FAILED
    assert leg.assessment.check == Check.UNVERIFIED
    assert "Blocked" in leg.assessment.reason
