"""Provider contract and accounting tests use synthetic replies and no network."""

import json
import subprocess
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from bugreplay.planning import local
from bugreplay.planning.provider import (
    INPUT_LIMIT,
    OUTPUT_LIMIT,
    REPLY_BYTES,
    Ledger,
    Limits,
    Prediction,
    ProviderError,
    Reply,
    Status,
    Tariff,
    Usage,
)

VALID = b'{"action":"remove_line","outcome":"unchanged"}'
TOKENS = Usage(input_tokens=125, output_tokens=10)
# A fictional tariff for integer budget tests. No external provider is called.
PRICE = Tariff(input_rate=200_000, output_rate=1_000_000)


def reply(content=VALID, usage=TOKENS):
    provider = Mock()
    provider.complete.return_value = Reply(content, usage)
    return provider


@pytest.mark.parametrize(
    "invalid",
    [
        b"",
        b"[]",
        b"null",
        b"{",
        b"\xff",
        b" " * (REPLY_BYTES + 1),
        b'{"action":"remove_line","action":"other","outcome":"unchanged"}',
        b'{"action":1,"outcome":"unchanged"}',
        b'{"action":"remove_line"}',
        b'{"action":"goto","outcome":"unchanged"}',
        b'{"action":"remove_line","outcome":"REPRODUCED"}',
        VALID[:-1] + b',"url":"https://outside.invalid"}',
        VALID[:-1] + b',"quantity":3}',
        VALID[:-1] + b',"steps":[{"op":"read_cart"}]}',
        VALID[:-1] + b',"approved":true}',
    ],
)
def test_invalid_predictions_fail_without_echo_or_free_retries(invalid):
    provider = reply(invalid)
    ledger = Ledger()
    with pytest.raises(ProviderError) as failure:
        ledger.request(provider, "example")
    assert failure.value.status == Status.INVALID
    assert ledger.calls[0].usage == TOKENS
    assert ledger.calls[0].estimated_micro_usd == 0
    assert ledger.tokens == 135
    assert "outside.invalid" not in ledger.calls[0].model_dump_json()
    with pytest.raises(ProviderError, match="budget_exhausted"):
        ledger.request(provider, "another")
    provider.complete.assert_called_once()


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (TimeoutError("private"), Status.TIMEOUT),
        (ProviderError(Status.LIMITED), Status.LIMITED),
        (RuntimeError("private"), Status.UNAVAILABLE),
    ],
)
def test_unknown_usage_retains_the_whole_reservation(failure, status):
    provider = reply()
    provider.complete.side_effect = failure
    ledger = Ledger(Limits(calls=2, tokens=4096, micro_usd=461), PRICE)
    with pytest.raises(ProviderError) as error:
        ledger.request(provider, "private")
    assert error.value.status == status
    assert ledger.calls[0].usage is None
    assert ledger.calls[0].estimated_micro_usd is None
    assert "private" not in ledger.calls[0].model_dump_json()
    assert ledger.tokens == 2048 and ledger.micro_usd == 461
    with pytest.raises(ProviderError, match="budget_exhausted"):
        ledger.request(provider, "example")
    provider.complete.assert_called_once()


@pytest.mark.parametrize(
    "limits",
    [
        Limits(calls=0, micro_usd=500),
        Limits(tokens=2047, micro_usd=500),
        Limits(micro_usd=460),
        Limits(),
    ],
)
def test_preflight_refuses_over_budget_before_dispatch(limits):
    provider = reply()
    ledger = Ledger(limits, PRICE)
    with pytest.raises(ProviderError, match="budget_exhausted"):
        ledger.request(provider, "example")
    provider.complete.assert_not_called()
    assert ledger.tokens == ledger.micro_usd == 0 and not ledger.calls


def test_actual_usage_releases_unused_budget_and_rounds_up():
    ledger = Ledger(Limits(calls=2, tokens=2183, micro_usd=496), PRICE)
    provider = reply()
    assert ledger.request(provider, "a") == Prediction(action="remove_line", outcome="unchanged")
    assert ledger.tokens == 135 and ledger.micro_usd == 35
    provider.complete.return_value = Reply(VALID, Usage(input_tokens=1, output_tokens=1))
    ledger.request(provider, "b")
    assert ledger.tokens == 137 and ledger.micro_usd == 37
    assert [c.estimated_micro_usd for c in ledger.calls] == [35, 2]


@pytest.mark.parametrize(
    "usage",
    [
        None,
        Usage(input_tokens=INPUT_LIMIT + 1, output_tokens=1),
        Usage(input_tokens=1, output_tokens=OUTPUT_LIMIT + 1),
    ],
)
def test_usage_is_required_and_bounded(usage):
    ledger = Ledger()
    with pytest.raises(ProviderError) as error:
        ledger.request(reply(usage=usage), "example")
    assert error.value.status == (Status.UNKNOWN_USAGE if usage is None else Status.OVER_LIMIT)
    assert ledger.calls[0].usage == usage


def test_usage_rejects_invalid_values():
    for value in (-1, True, "20", 3.5):
        with pytest.raises(ValidationError):
            Usage(input_tokens=value, output_tokens=1)


def test_missing_weights_do_not_start_a_process(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(local, "MODEL_PATH", tmp_path / "missing")
    with pytest.raises(ProviderError, match="unavailable"):
        local.LocalModel().complete("example")
    run.assert_not_called()


def test_worker_receives_only_bounded_settings_and_no_credentials(tmp_path, monkeypatch):
    model = tmp_path / "fixture"
    model.touch()
    monkeypatch.setattr(local, "MODEL_PATH", model)
    monkeypatch.setenv("PRIVATE_TEST_CREDENTIAL", "not-for-the-worker")
    run = Mock(side_effect=subprocess.TimeoutExpired("private", 1))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ProviderError, match="timeout"):
        local.LocalModel().complete("synthetic example")
    kwargs = run.call_args.kwargs
    assert kwargs["timeout"] == local.TIMEOUT_SECONDS
    assert kwargs["stderr"] == subprocess.DEVNULL
    assert "PRIVATE_TEST_CREDENTIAL" not in kwargs["env"]
    assert "synthetic example" not in str(run.call_args.args)
    request = json.loads(kwargs["input"])
    assert request["schema"]["additionalProperties"] is False
    assert set(request["schema"]["properties"]) == {"action", "outcome"}
    assert request["output_limit"] == OUTPUT_LIMIT
    assert request["input_limit"] == INPUT_LIMIT
    assert json.loads(request["data"]) == {"report": "synthetic example"}
