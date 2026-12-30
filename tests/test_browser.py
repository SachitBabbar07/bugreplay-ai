import json
import signal
import sys
from dataclasses import asdict
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from playwright.sync_api import expect, sync_playwright

from apps.shop.cart import Build
from apps.shop.server import live_shop, require_live_origin
from bugreplay import cart_ui
from bugreplay.__main__ import main, run_panel
from bugreplay.browser import measure
from bugreplay.plan import parse_plan, removal_plan
from bugreplay.planning.provider import Reply, Usage
from bugreplay.verification import Check, Verdict

pytestmark = pytest.mark.browser


def test_cart_panel_and_report(tmp_path: Path):
    folder = tmp_path / "evidence"
    deterministic = []

    def suggest(payload):
        checkpoint = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
        deterministic.append(checkpoint)
        if json.loads(payload)["pattern"] == "unchanged":
            raise TimeoutError("private message")
        return Reply(
            b'{"primary":"quantity","evidence":"change","alternative":"calculation",'
            b'"alternative_evidence":"expected"}',
            Usage(input_tokens=300, output_tokens=22),
        )

    analyst = Mock()
    analyst.complete.side_effect = suggest
    assert run_panel(folder, analyst=analyst)
    assert analyst.complete.call_count == len(deterministic) == 3
    assert all(s["status"] == "complete" and s["recorded_cases"] == 8 for s in deterministic)
    data = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    assert data["status"] == "complete"
    assert data["recorded_cases"] == data["planned_cases"] == 8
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
            saved = deterministic[0]["builds"][name][qty - 1]
            assert saved["analysis"] is None
            assert saved == {**result, "analysis": None}
            assert result["explanation"]["summary"] == result["assessment"]["reason"]
            if check == Check.PASS:
                assert result["analysis"] is None
            elif name == "original":
                assert result["analysis"]["status"] == "timeout"
            else:
                assert result["analysis"]["hypotheses"][0]["area"] == "quantity"
            plan = removal_plan(qty)
            assert result["plan_digest"] == plan.digest
            assert result["stopped_at_step"] is None
            assert result["stop_code"] is None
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
            expect(page.locator("details[open]")).to_contain_text("cart 200")
            expect(page.locator("details[open] aside")).to_contain_text("Alternative")
            assert page.locator('a[href^="#"]').evaluate_all(
                "(links) => links.every(a => document.querySelectorAll(a.hash).length === 1)"
            )
            page.get_by_role("link", name="See change").click()
            expect(page.locator(":target")).to_contain_text("₹2,000.00")
            page.locator(":target").get_by_role("link", name="After").click()
            expect(page.locator(":target")).to_contain_text("₹51,000.00")
            page.locator(":target").get_by_role("link", name="Step 7").click()
            expect(page.locator(":target")).to_contain_text("Read remaining rows")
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


def test_cli_sigint_preserves_checkpoint_and_stops_remaining_cases(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["bugreplay", "compare"])
    previous_handler = signal.getsignal(signal.SIGINT)
    original = cart_ui._wait_for_render
    bindings = []
    first_case = []

    def interrupt_second_case(traffic, cart, revision, control):
        if revision == 0:
            bindings.append(traffic.binding)
        if len(bindings) == 2 and revision == 1:
            (folder,) = (tmp_path / "artifacts").iterdir()
            checkpoint = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
            assert checkpoint["status"] == "running"
            assert checkpoint["recorded_cases"] == 1
            first_case.append(checkpoint["builds"]["original"][0])
            assert "Awaiting result" in (folder / "index.html").read_text(encoding="utf-8")
            signal.raise_signal(signal.SIGINT)
        return original(traffic, cart, revision, control)

    monkeypatch.setattr(cart_ui, "_wait_for_render", interrupt_second_case)
    with pytest.raises(SystemExit) as interrupted:
        main()
    assert interrupted.value.code == 130
    assert signal.getsignal(signal.SIGINT) is previous_handler
    assert len(bindings) == 2
    with pytest.raises(ValueError, match="live synthetic shop"):
        require_live_origin(bindings[0])
    (folder,) = (tmp_path / "artifacts").iterdir()
    data = json.loads((folder / "evidence.json").read_text(encoding="utf-8"))
    assert data["status"] == "cancelled"
    assert data["recorded_cases"] == 2 and data["planned_cases"] == 8
    first, second = data["builds"]["original"]
    assert first == first_case[0] and first["assessment"]["verdict"] == Verdict.REPRODUCED
    assert second["assessment"]["verdict"] == Verdict.CANCELLED
    assert second["stopped_at_step"] == 2
    assert not any(data["builds"][build] for build in ("partial", "reference", "alternative"))
    html = (folder / "index.html").read_text(encoding="utf-8")
    assert "Comparison cancelled" in html
    assert html.count("Not started") == 6
    assert not list(folder.glob("*.tmp"))


@pytest.mark.parametrize("matches", [0, 2])
def test_require_unique_removal_control(tmp_path, monkeypatch, matches):
    monkeypatch.setattr(cart_ui, "SETTLE_SECONDS", 1)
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
    assert leg.stop_code == "control_mismatch"
    assert leg.frames == ["before.png", "failure.png"]
    assert (tmp_path / "leg" / "failure.png").stat().st_size > 0
    assert not any(e.action == "Remove Arc Mouse" for e in leg.events)


def test_late_control_must_be_unique_before_single_click(tmp_path, monkeypatch):
    _patch_shop(
        tmp_path,
        monkeypatch,
        "row.append(top, controls);",
        """
        if (sku === "mouse") {
          const remove = controls.lastChild;
          remove.remove();
          setTimeout(() => controls.append(remove), 500);
        }
        row.append(top, controls);
        """,
    )
    with sync_playwright() as pw, live_shop(Build.REFERENCE) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.assessment.check == Check.PASS
    assert len(leg.diagnostics.responses) == 4
    assert sum(e.action == "Remove Arc Mouse" for e in leg.events) == 1


def test_action_timeout_stops_at_first_step(tmp_path, monkeypatch):
    monkeypatch.setattr(cart_ui, "ACTION_SECONDS", 0)
    with sync_playwright() as pw, live_shop(Build.REFERENCE) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.stop_code == "action_timeout"
    assert leg.stopped_at_step == 1
    assert leg.assessment.verdict == Verdict.EXECUTION_FAILED
    assert not leg.events and not leg.diagnostics.responses


def test_delayed_render_ignores_intermediate_stale_amount(tmp_path, monkeypatch):
    _patch_shop(
        tmp_path,
        monkeypatch,
        "render(snapshot.subtotal);",
        """
        if (action === "remove") {
          render(5100000);
          console.warn("test-private-warning");
          console.error("test-private-error");
          setTimeout(() => { throw Error("test-private-page"); }, 0);
          await new Promise(resolve => setTimeout(resolve, 300));
        }
        render(snapshot.subtotal);
        """,
    )
    with sync_playwright() as pw, live_shop(Build.REFERENCE) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.assessment.check == Check.PASS
    assert leg.after.subtotal_paise == 5_000_000
    assert leg.diagnostics.console_warnings == 1
    assert leg.diagnostics.console_errors == 1
    assert leg.diagnostics.page_errors == 1
    assert [item.endpoint for item in leg.diagnostics.responses] == ["catalog"] + ["cart"] * 3
    assert all(item.status == 200 for item in leg.diagnostics.responses)
    serialized = json.dumps(asdict(leg))
    assert "test-private" not in serialized
    assert "127.0.0.1" not in serialized


def test_acknowledged_but_unsettled_update_is_inconclusive(tmp_path, monkeypatch):
    _patch_shop(
        tmp_path,
        monkeypatch,
        "render(snapshot.subtotal);",
        'if (action !== "remove") render(snapshot.subtotal);',
    )
    monkeypatch.setattr(cart_ui, "SETTLE_SECONDS", 1)
    with sync_playwright() as pw, live_shop(Build.REFERENCE) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.assessment.verdict == Verdict.INCONCLUSIVE
    assert leg.assessment.check == Check.UNVERIFIED
    assert leg.stopped_at_step == 5
    assert leg.diagnostics.responses[-1].status == 200
    assert len(leg.diagnostics.responses) == 4
    assert leg.after is None
    assert leg.frames == ["before.png", "failure.png"]


def test_crashed_renderer_is_cleaned_up_and_next_case_works(tmp_path, monkeypatch):
    original = cart_ui.mutate
    handles = []

    def crash_on_remove(traffic, cart, step, revision, control):
        if isinstance(step, cart_ui.RemoveLine) and not handles:
            page = traffic.page
            handles.append((page.context, page.context.browser))
            # Closing the crashed target releases the outstanding CDP call.
            page.on("crash", lambda target: target.close())
            page.context.new_cdp_session(page).send("Page.crash")
        return original(traffic, cart, step, revision, control)

    monkeypatch.setattr(cart_ui, "mutate", crash_on_remove)
    with sync_playwright() as pw, live_shop(Build.REFERENCE) as binding:
        failed = measure(pw, binding, removal_plan(1), tmp_path / "crash")
        context, process = handles[0]
        assert not context.pages and not process.is_connected()
        recovered = measure(pw, binding, removal_plan(1), tmp_path / "new")
    with pytest.raises(ValueError, match="live synthetic shop"):
        require_live_origin(binding)
    assert failed.diagnostics.crashed and failed.stop_code == "page_crashed"
    assert failed.assessment.verdict == Verdict.EXECUTION_FAILED
    assert failed.assessment.check == Check.UNVERIFIED
    assert failed.stopped_at_step == 5
    assert failed.frames == ["before.png"]
    assert recovered.assessment.check == Check.PASS
    assert not recovered.diagnostics.crashed


def test_cancel_while_waiting_stops_before_read_and_closes_browser(tmp_path, monkeypatch):
    cancel = Event()
    wait = cart_ui._wait_for_render
    handles = []

    def cancel_on_remove(traffic, cart, revision, control):
        if revision == 3:
            handles.append((traffic.page.context, traffic.page.context.browser))
            cancel.set()
        return wait(traffic, cart, revision, control)

    monkeypatch.setattr(cart_ui, "_wait_for_render", cancel_on_remove)
    with sync_playwright() as pw, live_shop(Build.REFERENCE) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg", cancel=cancel)
        context, process = handles[0]
        assert not context.pages and not process.is_connected()
    assert leg.assessment.verdict == Verdict.CANCELLED
    assert leg.assessment.check == Check.UNVERIFIED
    assert leg.stopped_at_step == 5
    assert len(leg.events) == 4
    assert leg.frames == ["before.png"]
    assert leg.after is None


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
    assert leg.stop_code == "traffic_blocked"
    assert not leg.frames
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
