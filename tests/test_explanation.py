"""A provider may suggest an investigation. The recorded result belongs to the verifier."""

import json
from dataclasses import asdict, replace
from unittest.mock import Mock

import pytest

from bugreplay.browser import Event, Leg
from bugreplay.explanation import LocalAnalyst, analyse, explain
from bugreplay.plan import removal_plan
from bugreplay.planning.provider import Ledger, Limits, Reply, Status, Usage
from bugreplay.report import write_report
from bugreplay.verification import Cart, Line, Verdict, assess_removal

PLAN = removal_plan(2)
USAGE = Usage(input_tokens=320, output_tokens=22)
VALID = {
    "primary": "quantity",
    "evidence": "change",
    "alternative": "calculation",
    "alternative_evidence": "expected",
}


def measured(displayed=5_100_000):
    laptop = Line("laptop", 1, 5_000_000)
    before = Cart((laptop, Line("mouse", 2, 100_000)), 5_200_000)
    after = Cart((laptop,), displayed)
    return Leg(
        2,
        PLAN.digest,
        before=before,
        after=after,
        assessment=assess_removal(before, after, 2),
        events=[
            Event(step, "private event", "private time", 100, 200 if step == 6 else None)
            for step in range(1, 9)
        ],
        frames=["after.png"],
        warnings=["private warning"],
    )


def provider(data):
    fake = Mock()
    fake.complete.return_value = Reply(json.dumps(data).encode(), USAGE)
    return fake


def test_numeric_evidence_cites_only_captured_sources_and_is_independent_of_the_model():
    leg = measured()
    original = asdict(leg)
    explanation = explain(leg, PLAN)
    facts = {item.id: item for item in explanation.evidence}
    assert facts["before"].step == 5 and facts["before"].frame is None
    assert facts["after"].step == 7 and facts["after"].frame == "after.png"
    assert facts["remove"].step == 6 and "HTTP 200" in facts["remove"].detail
    assert facts["expected"].step == 8 and "₹50,000.00" in facts["expected"].detail
    assert "₹2,000.00" in facts["change"].detail and "₹1,000.00" in facts["change"].detail
    assert explanation.pattern == "one_unit"
    fake = provider(VALID)
    result = analyse(explanation, fake, Ledger())
    assert result.status == Status.RECEIVED and result.call.usage == USAGE
    assert [h.area for h in result.hypotheses] == ["quantity", "calculation"]
    assert all(h.evidence_id in facts and h.check for h in result.hypotheses)
    payload = fake.complete.call_args.args[0]
    assert json.loads(payload)["facts"] == {k: v.detail for k, v in facts.items()}
    assert LocalAnalyst().data(payload) == payload
    for forbidden in ("private", "partial", "INCONCLUSIVE", "FAIL", PLAN.digest, "png"):
        assert forbidden not in payload
    assert asdict(leg) == original


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"primary": "refresh"}, Status.CONFLICT),
        ({"primary": "calculation", "evidence": "expected"}, Status.CONFLICT),
        ({"evidence": "expected", "alternative_evidence": "change"}, Status.CONFLICT),
        ({"evidence": "other-case/change"}, Status.INVALID),
        ({"verdict": "REPRODUCED"}, Status.INVALID),
        ({"check": "PASS"}, Status.INVALID),
        ({"confidence": 1}, Status.INVALID),
        ({"primary": "<script>outside</script>"}, Status.INVALID),
    ],
)
def test_unsafe_or_unsupported_analysis_cannot_rewrite_html_or_json(tmp_path, fields, status):
    leg = measured()
    result = analyse(explain(leg, PLAN), provider(VALID | fields), Ledger())
    assert result.status == status and not result.hypotheses
    write_report(
        tmp_path, {"partial": [leg]}, "2026-12-30", (PLAN,), analyses={("partial", 2): result}
    )
    data = (tmp_path / "evidence.json").read_text(encoding="utf-8")
    saved = json.loads(data)["builds"]["partial"][0]
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert saved["assessment"] == asdict(leg.assessment)
    assert saved["analysis"]["status"] == status
    assert "outside" not in data + html
    assert "Optional analysis unavailable" in html
    assert "Different discrepancy" in html and "Inconclusive" in html


def test_missing_reference_and_provider_failure_preserve_verified_result():
    leg = measured(5_200_000)
    explanation = explain(leg, PLAN)
    fake = provider(VALID | {"primary": "refresh"})
    assert analyse(explanation, fake, Ledger()).status == Status.RECEIVED
    incomplete = replace(explanation, evidence=explanation.evidence[:-1])
    assert analyse(incomplete, fake, Ledger()).status == Status.CONFLICT
    assert analyse(explanation, fake, Ledger(Limits(calls=0))).status == Status.BUDGET
    fake.complete.side_effect = TimeoutError("private")
    result = analyse(explanation, fake, Ledger())
    assert result.status == Status.TIMEOUT and "private" not in result.model_dump_json()
    assert leg.assessment.verdict == Verdict.REPRODUCED


@pytest.mark.parametrize(
    "verdict", [Verdict.CANCELLED, Verdict.EXECUTION_FAILED, Verdict.INCONCLUSIVE]
)
def test_interruption_has_no_guessed_step_or_model_call(verdict):
    leg = Leg(2, PLAN.digest, stopped_at_step=6, frames=["failure.png"])
    leg.stop("interrupted", "Incomplete.", verdict)
    explanation = explain(leg, PLAN)
    (gap,) = explanation.evidence
    assert gap.id == "gap" and gap.frame == "failure.png"
    assert "step 6" in gap.detail and gap.step is None
    fake = Mock()
    assert analyse(explanation, fake, Ledger()) is None
    fake.complete.assert_not_called()


def test_pass_and_unrecognized_changes_skip_analysis_and_wrong_plan_is_rejected():
    fake = Mock()
    for displayed in (5_000_000, 5_015_000):
        assert analyse(explain(measured(displayed), PLAN), fake, Ledger()) is None
    fake.complete.assert_not_called()
    with pytest.raises(ValueError, match="matching plan"):
        explain(measured(), removal_plan(1))
