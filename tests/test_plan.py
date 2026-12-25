import json
import sys

import pytest
from pydantic import ValidationError

from bugreplay.__main__ import main
from bugreplay.plan import MAX_PLAN_BYTES, MAX_STEPS, CartPlan, parse_plan, removal_plan


@pytest.mark.parametrize("quantity", [1, 2, 3])
def test_plan_round_trip_and_stable_identity(quantity):
    plan = removal_plan(quantity)
    data = plan.model_dump(mode="json")
    decoded = parse_plan(json.dumps(data, sort_keys=True, indent=1).encode())
    assert decoded == plan
    assert decoded.digest == plan.digest
    assert len(plan.steps) == 6 + quantity
    assert plan.steps[-1].before_step == quantity + 3
    assert plan.steps[-1].after_step == quantity + 5
    with pytest.raises(ValidationError):
        plan.steps[1].sku = "mouse"


def test_independent_setup_order_is_accepted_and_changes_digest():
    plan = removal_plan(1)
    data = plan.model_dump(mode="json")
    data["steps"][1:3] = reversed(data["steps"][1:3])
    reversed_setup = parse_plan(json.dumps(data).encode())
    assert reversed_setup.digest != plan.digest
    assert reversed_setup.steps[1].sku == "mouse"


@pytest.mark.parametrize("quantity", [0, 4, True, False, 1.0, "2", None, 10**12])
def test_invalid_quantity_never_expands(quantity):
    with pytest.raises(ValueError):
        removal_plan(quantity)
    payload = removal_plan(1).model_dump(mode="json")
    payload["quantity"] = quantity
    with pytest.raises(ValueError):
        parse_plan(json.dumps(payload).encode())


@pytest.mark.parametrize(
    "extra",
    [
        {"url": "http://127.0.0.1:1234"},
        {"selector": ".remove"},
        {"rule": "unknown"},
        {"quantity": 3},
        {"steps": [{"op": "open_shop"}] * (MAX_STEPS + 1)},
    ],
)
def test_plan_shape_and_semantics(extra):
    payload = removal_plan(1).model_dump(mode="json") | extra
    with pytest.raises(ValueError):
        parse_plan(json.dumps(payload).encode())


@pytest.mark.parametrize(
    ("index", "fields"),
    [
        (0, {"op": "navigate"}),
        (0, {"url": "untrusted_value"}),
        (1, {"sku": "untrusted_value"}),
        (1, {"selector": "untrusted_value"}),
        (1, {"sku": "mouse"}),
        (2, {"op": "increase"}),
        (3, {"sku": "laptop"}),
        (3, {"op": "remove_line"}),
        (4, {"op": "open_shop"}),
        (5, {"sku": "laptop"}),
        (5, {"op": "increase"}),
        (6, {"op": "add", "sku": "laptop"}),
        (7, {"before_step": 6}),
        (7, {"before_step": 7, "after_step": 5}),
        (7, {"before_step": 5, "after_step": 5}),
        (7, {"after_step": 9}),
        (7, {"before_step": True}),
        (7, {"expected_paise": 0}),
    ],
)
def test_invalid_actions_and_references_are_refused(index, fields):
    data = removal_plan(2).model_dump(mode="json")
    data["steps"][index].update(fields)
    with pytest.raises(ValueError) as error:
        parse_plan(json.dumps(data).encode())
    assert "untrusted_value" not in str(error.value)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"\xff",
        b"{",
        b"[]" * MAX_PLAN_BYTES,
        b"[" * 2000 + b"]" * 2000,
        removal_plan(1).model_dump_json().replace('"op":"add"', '"op":"other","op":"add"').encode(),
    ],
)
def test_invalid_bytes_and_duplicate_keys(payload):
    with pytest.raises(ValueError):
        parse_plan(payload)


def test_revalidate_unchecked_model_copy():
    plan = removal_plan(1)
    invalid = plan.model_copy(update={"quantity": 2})
    with pytest.raises(ValidationError):
        CartPlan.model_validate(invalid)


def test_cli_preview_and_validation_do_not_launch_browser(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("bugreplay.__main__.sync_playwright", lambda: pytest.fail("Unexpected run"))
    monkeypatch.setattr(sys, "argv", ["bugreplay", "plan", "--quantity", "3"])
    main()
    plan = tmp_path / "plan.json"
    plan.write_text(capsys.readouterr().out, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["bugreplay", "validate", str(plan)])
    main()
    assert removal_plan(3).digest in capsys.readouterr().out
    plan.write_bytes(b" " * (MAX_PLAN_BYTES + 1))
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert not (tmp_path / "artifacts").exists()
