"""Structured planning tests with scripted providers. These are not model scores."""

import io
import json
import sys
from unittest.mock import Mock

import pytest

from bugreplay import __main__ as cli
from bugreplay.plan import removal_plan
from bugreplay.planning import catalog, local
from bugreplay.planning.intent import Review, Unsupported
from bugreplay.planning.model import (
    Blocked,
    approve_model_review,
    plan_with_model,
    resume_review,
)
from bugreplay.planning.parser import approved_plan, interpret
from bugreplay.planning.provider import Ledger, Limits, ProviderError, Reply, Status, Usage

REPORT = b"My cart subtotal stayed the same after I removed two mice."
SLANG = b"I tossed the mouse out of my cart. The subtotal never budged."


def provider(action="remove_line", outcome="unchanged"):
    fake = Mock()
    fake.complete.return_value = Reply(
        json.dumps({"action": action, "outcome": outcome}).encode(),
        Usage(input_tokens=210, output_tokens=12),
    )
    return fake


def test_same_plan_different_approval_and_no_second_call():
    fake = provider()
    run = plan_with_model(REPORT, fake, Ledger())
    offline = interpret(REPORT)
    review = run.decision
    assert review.proposal.mode == "local_model"
    assert review.proposal.plan == offline.proposal.plan == removal_plan(2)
    assert review.approval_sha256 != offline.approval_sha256
    assert run.call.usage.output_tokens == 12
    assert approve_model_review(REPORT, run.resume, (), review.approval_sha256) == removal_plan(2)
    with pytest.raises(ValueError, match="Approval"):
        approved_plan(REPORT, (), review.approval_sha256)
    with pytest.raises(ValueError, match="Approval"):
        approve_model_review(REPORT, run.resume, (), offline.approval_sha256)
    fake.complete.assert_called_once()


def test_provider_contributes_supported_facts_with_exact_evidence_offsets():
    assert interpret(SLANG) == catalog.ACTION
    run = plan_with_model(SLANG, provider(), Ledger())
    assert isinstance(run.decision, Review)
    proposal = run.decision.proposal
    phrases = {f.field: SLANG[slice(*f.span)] for f in proposal.facts if f.source == "model"}
    assert phrases == {"action": b"tossed the mouse out of", "outcome": b"subtotal never budged"}
    assert proposal.plan == removal_plan(1)
    assert "tossed" not in run.model_dump_json()


@pytest.mark.parametrize(
    ("text", "question"),
    [
        (b"I removed the mouse but the subtotal never changed.", catalog.SURFACE),
        (b"The subtotal in the cart is stuck.", catalog.ACTION),
        (b"I clicked Remove on the mouse and the cart subtotal stayed the same.", catalog.EFFECT),
        (b"Removed the mouse from the basket. Subtotal.", catalog.OUTCOME),
        (b"Removed the mouse from the basket.", catalog.AMOUNT),
        (b"Removed mice from the cart. Subtotal is stale.", catalog.QUANTITY),
        (
            b"I removed a mouse from the cart. The subtotal should stay unchanged.",
            catalog.EXPECTATION,
        ),
        (b"I never tossed the mouse out of the cart. Subtotal is stale.", catalog.ACTION),
    ],
)
def test_model_cannot_bypass_missing_or_contradictory_details(text, question):
    run = plan_with_model(text, provider(), Ledger())
    assert run.decision == question
    with pytest.raises(ValueError, match="Approval"):
        approve_model_review(text, run.resume, (), "guessed")


def test_resume_binds_input_and_revalidates_answers():
    text = b"Removed the mouse from my cart."
    fake = provider()
    run = plan_with_model(text, fake, Ledger())
    first = ("amount=subtotal",)
    assert resume_review(text, run.resume, first).decision == catalog.OUTCOME
    both = (*first, "outcome=unchanged")
    result = resume_review(text, run.resume, both)
    assert result.call is None
    assert isinstance(result.decision, Review)
    with pytest.raises(ValueError, match="Approval"):
        approve_model_review(
            text, run.resume, (*first, "outcome=verify_sum"), result.decision.approval_sha256
        )
    with pytest.raises(ValueError, match="saved interpretation"):
        resume_review(text + b" edited", run.resume, both)
    for token in ("", run.resume.replace("unchanged", "verify_sum"), run.resume + "a", "z" * 1000):
        with pytest.raises(ValueError, match="saved interpretation"):
            resume_review(text, token, both)
    fake.complete.assert_called_once()


def test_schema_valid_but_contradictory_outcome_stops():
    result = plan_with_model(REPORT, provider(outcome="verify_sum"), Ledger())
    assert result.decision == Blocked(code=Status.CONFLICT)
    assert result.call.usage.input_tokens == 210
    assert result.resume is None


@pytest.mark.parametrize(
    "payload",
    [
        REPORT + b" Visit https://outside.invalid",
        REPORT + b" My password is private",
        b"Cart subtotal stuck after deleting 4 mice.",
        b"I could not remove a mouse from my cart. The subtotal was frozen.",
        b"Checkout subtotal wrong after removing the mouse.",
    ],
)
def test_unsupported_reports_never_reach_provider(payload):
    fake = provider()
    result = plan_with_model(payload, fake, Ledger())
    assert isinstance(result.decision, Unsupported)
    assert result.resume is result.call is None
    fake.complete.assert_not_called()


def test_abstention_and_unsupported_action_do_not_generate_a_plan():
    assert plan_with_model(REPORT, provider(action="missing"), Ledger()).decision == catalog.ACTION
    result = plan_with_model(REPORT, provider(action="other"), Ledger())
    assert isinstance(result.decision, Unsupported) and result.resume is None


def test_failure_budget_and_sensitive_messages():
    fake = provider()
    fake.complete.side_effect = RuntimeError("private model failure")
    result = plan_with_model(REPORT, fake, Ledger())
    assert "private" not in result.model_dump_json()
    assert result.decision.code == Status.UNAVAILABLE and result.resume is None
    result = plan_with_model(REPORT, fake, Ledger(Limits(tokens=0)))
    assert result.decision.code == Status.BUDGET and result.call is None
    fake.complete.assert_called_once()


def test_wrong_model_checksum_fails_before_loading_native_runtime(tmp_path, monkeypatch):
    fake = tmp_path / "weights"
    fake.write_bytes(b"not weights")
    monkeypatch.setattr(local, "MODEL_PATH", fake)
    with pytest.raises(ProviderError, match="weights_mismatch"):
        local.LocalModel().complete("example")


def _intake(monkeypatch, *options):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(REPORT)))
    monkeypatch.setattr(sys, "argv", ["bugreplay", "intake", *options])
    cli.main()


def test_opt_in_approval_workflow_does_not_replan_or_expose_input(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    fake = provider()
    export = Mock(return_value=True)
    monkeypatch.setattr(cli, "LocalModel", lambda: fake)
    monkeypatch.setattr(cli, "export_case", export)
    _intake(monkeypatch, "--json")
    assert json.loads(capsys.readouterr().out)["proposal"]["mode"] == "deterministic"
    fake.complete.assert_not_called()
    _intake(monkeypatch, "--local-model", "--json")
    output = capsys.readouterr().out
    assert REPORT.decode() not in output
    data = json.loads(output)
    assert data["model"] == local.MODEL
    assert data["call"]["estimated_micro_usd"] == 0
    digest = data["decision"]["approval_sha256"]
    with pytest.raises(SystemExit) as error:
        _intake(monkeypatch, "--local-model", "--approve", digest)
    assert error.value.code == 2
    assert not list(tmp_path.iterdir())
    export.assert_not_called()
    _intake(monkeypatch, "--resume", data["resume"], "--approve", digest)
    fake.complete.assert_called_once()
    export.assert_called_once()
    assert export.call_args.args[1] == removal_plan(2)


def test_model_draft_edits_reuse_interpretation_and_require_new_approval(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    fake = provider()
    export = Mock(return_value=True)
    monkeypatch.setattr(cli, "LocalModel", lambda: fake)
    monkeypatch.setattr(cli, "export_case", export)
    _intake(monkeypatch, "--draft", "cart", "--json", "--local-model")
    first = json.loads(capsys.readouterr().out)
    args = ("--draft", "cart", "--resume", first["resume"])
    _intake(monkeypatch, *args, "--first-add", "mouse", "--json")
    edited = json.loads(capsys.readouterr().out)["decision"]
    assert edited["revision"] == 2
    with pytest.raises(SystemExit):
        _intake(monkeypatch, *args, "--approve", first["decision"]["approval_sha256"])
    export.assert_not_called()
    _intake(monkeypatch, *args, "--approve", edited["approval_sha256"])
    fake.complete.assert_called_once()
    export.assert_called_once()
    assert export.call_args.args[1].steps[1].sku == "mouse"


def test_unavailable_worker_offers_manual_path_without_silent_fallback(
    monkeypatch, capsys, tmp_path
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(local, "MODEL_PATH", tmp_path / "absent")
    with pytest.raises(SystemExit) as error:
        _intake(monkeypatch, "--local-model")
    assert error.value.code == 3
    output = capsys.readouterr().out
    assert "unavailable" in output and "deterministic" in output
    assert "approve" not in output and not list(tmp_path.iterdir())
