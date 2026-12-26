import json
from dataclasses import asdict
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from playwright.sync_api import Error as BrowserError
from pydantic import ValidationError

from apps.shop.cart import Build
from apps.shop.server import ShopBinding, live_shop, require_live_origin
from bugreplay.browser import Leg, _capture, measure
from bugreplay.diagnostics import MAX_RESPONSES, Diagnostics
from bugreplay.plan import removal_plan
from bugreplay.report import write_report
from bugreplay.verification import Check, Verdict


@pytest.mark.parametrize(
    "binding",
    [ShopBinding(), "http://127.0.0.1:8020", "https://outside.invalid", None],
)
def test_unknown_target_fails_before_launch_or_artifact_creation(binding, tmp_path):
    pw = Mock()
    with pytest.raises(ValueError, match="live synthetic shop"):
        measure(pw, binding, removal_plan(1), tmp_path / "leg")
    pw.chromium.launch.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_completed_shop_cannot_be_reused(tmp_path):
    pw = Mock()
    with live_shop(Build.REFERENCE) as binding:
        assert require_live_origin(binding).startswith("http://127.0.0.1:")
    with pytest.raises(ValueError, match="live synthetic shop"):
        measure(pw, binding, removal_plan(1), tmp_path / "leg")
    pw.chromium.launch.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_runner_revalidates_nested_actions_before_launch(tmp_path):
    pw = Mock()
    plan = removal_plan(1)
    forged = plan.steps[-1].model_copy(update={"before_step": 6})
    altered = plan.model_copy(update={"steps": (*plan.steps[:-1], forged)})
    with live_shop(Build.ORIGINAL) as binding, pytest.raises(ValidationError):
        measure(pw, binding, altered, tmp_path / "leg")
    pw.chromium.launch.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_frame_limit_is_cumulative(tmp_path, monkeypatch):
    monkeypatch.setattr("bugreplay.browser.FRAME_BUDGET_BYTES", 10)
    leg = Leg(1, removal_plan(1).digest)
    page = Mock()
    page.screenshot.side_effect = [bytes(10), bytes(1)]
    _capture(page, tmp_path, leg, "before.png")
    _capture(page, tmp_path, leg, "after.png")
    assert leg.frame_bytes == 10
    assert leg.frames == ["before.png"]
    assert len(leg.warnings) == 1
    assert not (tmp_path / "after.png").exists()


def test_refuse_report_when_plan_digest_differs(tmp_path: Path):
    plan = removal_plan(1)
    different = removal_plan(2)
    runs = {"reference": [Leg(1, different.digest)]}
    with pytest.raises(ValueError, match="plan revisions"):
        write_report(tmp_path, runs, "2026-12-25", (plan,))
    with pytest.raises(ValueError, match="plan revisions"):
        write_report(tmp_path, runs, "2026-12-25", (plan, different), partial="running")
    assert not list(tmp_path.iterdir())


def test_cancel_before_start_never_launches(tmp_path):
    pw = Mock()
    stop = Event()
    stop.set()
    with live_shop(Build.ORIGINAL) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg", cancel=stop)
    assert leg.assessment.verdict == Verdict.CANCELLED
    assert leg.stop_code == "cancelled"
    pw.chromium.launch.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_expired_case_budget_stops_before_setup(tmp_path, monkeypatch):
    pw = Mock()
    monkeypatch.setattr("bugreplay.browser.CASE_SECONDS", 0)
    with live_shop(Build.ORIGINAL) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg")
    assert leg.stop_code == "case_timeout"
    assert leg.assessment.verdict == Verdict.EXECUTION_FAILED
    assert leg.assessment.check == Check.UNVERIFIED
    pw.chromium.launch.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_cleanup_failure_does_not_mask_cancellation_or_leak_browser_message(tmp_path):
    pw = Mock()
    browser = pw.chromium.launch.return_value
    browser.version = "test"
    context = browser.new_context.return_value
    stop = Event()

    def disconnect():
        stop.set()
        raise BrowserError("sensitive driver detail")

    context.new_page.side_effect = disconnect
    context.close.side_effect = BrowserError("sensitive cleanup detail")
    with live_shop(Build.ORIGINAL) as binding:
        leg = measure(pw, binding, removal_plan(1), tmp_path / "leg", cancel=stop)
    context.close.assert_called_once()
    browser.close.assert_called_once()
    assert leg.warnings
    assert leg.assessment.verdict == Verdict.CANCELLED
    assert "sensitive" not in json.dumps(asdict(leg))


def test_network_diagnostics_are_bounded_and_discard_unknown_paths():
    diagnostics = Diagnostics()
    page = Mock()
    diagnostics.attach(page, "http://127.0.0.1:1234")
    callbacks = dict(call.args for call in page.on.call_args_list)
    for url in ("http://127.0.0.1:1234/cart?private", "http://127.0.0.1:4321/cart"):
        callbacks["response"](Mock(url=url, status=403))
    for _ in range(MAX_RESPONSES + 1):
        callbacks["response"](Mock(url="http://127.0.0.1:1234/cart", status=200))
    assert diagnostics.responses_truncated
    assert len(diagnostics.responses) == MAX_RESPONSES
    assert all(r.endpoint == "cart" and r.status == 200 for r in diagnostics.responses)


def test_report_keeps_last_checkpoint_if_replacement_fails(tmp_path, monkeypatch):
    plan = removal_plan(1)
    builds = {"reference": []}
    write_report(tmp_path, builds, "2026-12-26", (plan,), partial="running")
    previous = (tmp_path / "evidence.json").read_bytes()
    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("storage error")))
    with pytest.raises(OSError, match="storage error"):
        write_report(tmp_path, builds, "2026-12-26", (plan,), partial="cancelled")
    assert (tmp_path / "evidence.json").read_bytes() == previous
    assert not list(tmp_path.glob("*.tmp"))


def test_unverified_case_prevents_complete_headline(tmp_path):
    plan = removal_plan(1)
    leg = Leg(1, plan.digest, frames=["failure.png"], stopped_at_step=5)
    leg.stop("control_mismatch", "Control unavailable.")
    write_report(tmp_path, {"reference": [leg]}, "2026-12-26", (plan,))
    data = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert data["status"] == "incomplete"
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "Comparison incomplete" in html and "1 unverified" in html
    assert "reference-1/failure.png" in html
