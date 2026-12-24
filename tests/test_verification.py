import pytest

from bugreplay.verification import (
    Cart,
    Check,
    EvidenceGap,
    Line,
    Verdict,
    assess_removal,
    read_paise,
)

LAPTOP = Line("laptop", 1, 25_025)
MOUSE = Line("mouse", 2, 599)
START = Cart((LAPTOP, MOUSE), 26_223)


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("₹0.00", 0),
        ("₹ 4.01", 401),
        ("₹50,000.00", 5_000_000),
        ("₹\u00a01,23,456.75", 12_345_675),
        ("₹\u202f1000.90", 100_090),
    ],
)
def test_parse_inr_in_minor_units(text, amount):
    assert read_paise(text) == amount


@pytest.mark.parametrize(
    "text", ["", "₹100", "$1.00", "₹1,2.00", "₹5.001", "₹ 2.0", "₹-3.00", "₹1.00 + ₹2.00"]
)
def test_ambiguous_amount_is_missing_evidence(text):
    with pytest.raises(EvidenceGap):
        read_paise(text)


@pytest.mark.parametrize(
    ("amount", "verdict", "check"),
    [
        (26_223, Verdict.REPRODUCED, Check.FAIL),
        (25_624, Verdict.INCONCLUSIVE, Check.FAIL),
        (25_025, Verdict.NOT_REPRODUCED, Check.PASS),
    ],
)
def test_checkout_rule_and_symptom_are_independent(amount, verdict, check):
    decision = assess_removal(START, Cart((LAPTOP,), amount), 2)
    assert decision.expected_paise == 25_025
    assert (decision.verdict, decision.check) == (verdict, check)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (START, START),
        (Cart((LAPTOP,), 25_025), START),
        (Cart(START.lines, 1), Cart((LAPTOP,), 25_025)),
        (START, Cart((MOUSE,), 26_223)),
        (START, Cart((Line("laptop", 1, 30_000),), 26_223)),
        (START, Cart((LAPTOP, LAPTOP), 26_223)),
        (Cart((LAPTOP, Line("mouse", 2, 0)), 25_025), Cart((LAPTOP,), 25_025)),
    ],
)
def test_insufficient_proof_does_not_count_as_a_bug(before, after):
    decision = assess_removal(before, after, 2)
    assert decision.verdict == Verdict.INCONCLUSIVE
    assert decision.check == Check.UNVERIFIED
    assert decision.expected_paise is None
