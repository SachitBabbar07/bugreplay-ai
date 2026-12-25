from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from apps.shop.cart import Build
from apps.shop.server import ShopBinding, live_shop, require_live_origin
from bugreplay.browser import Leg, _capture, measure
from bugreplay.plan import removal_plan
from bugreplay.report import write_report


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
    assert not list(tmp_path.iterdir())
