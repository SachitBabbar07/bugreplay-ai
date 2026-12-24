"""Classify a stale-subtotal complaint using observable state, independent of shop logic."""

import re
from dataclasses import dataclass
from enum import StrEnum

_AMOUNT = re.compile(
    r"₹[ \u00a0\u202f]?((?:[1-9][0-9]?(?:,[0-9]{2})*,[0-9]{3})|(?:0|[1-9][0-9]*))\.([0-9]{2})"
)


class EvidenceGap(ValueError):
    """The observation cannot establish the required business fact."""


def read_paise(text: str) -> int:
    """Accept plain and Indian-grouped amounts with exactly two decimal places."""
    match = _AMOUNT.fullmatch(text.strip()) if len(text) <= 32 else None
    if match is None:
        raise EvidenceGap("Expected an unambiguous INR amount.")
    return int(match[1].replace(",", "")) * 100 + int(match[2])


class Verdict(StrEnum):
    REPRODUCED = "REPRODUCED"
    NOT_REPRODUCED = "NOT_REPRODUCED"
    INCONCLUSIVE = "INCONCLUSIVE"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    CANCELLED = "CANCELLED"


class Check(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNVERIFIED = "UNVERIFIED"


@dataclass(frozen=True)
class Line:
    sku: str
    quantity: int
    unit_paise: int


@dataclass(frozen=True)
class Cart:
    lines: tuple[Line, ...]
    subtotal_paise: int


@dataclass(frozen=True)
class Assessment:
    verdict: Verdict
    check: Check
    reason: str
    expected_paise: int | None = None


def assess_removal(before: Cart, after: Cart, quantity: int) -> Assessment:
    """Assumes a settled, fee-free merchandise subtotal after a whole-line removal."""
    initial = {line.sku: line for line in before.lines}
    if len(before.lines) != 2 or set(initial) != {"laptop", "mouse"}:
        return Assessment(Verdict.INCONCLUSIVE, Check.UNVERIFIED, "Unexpected starting lines.")
    retained = initial["laptop"]
    removed = initial["mouse"]
    if (
        retained.quantity != 1
        or removed.quantity != quantity
        or quantity < 1
        or min(retained.unit_paise, removed.unit_paise) <= 0
    ):
        return Assessment(Verdict.INCONCLUSIVE, Check.UNVERIFIED, "Unexpected quantity or price.")
    if sum(line.quantity * line.unit_paise for line in before.lines) != before.subtotal_paise:
        return Assessment(Verdict.INCONCLUSIVE, Check.UNVERIFIED, "Incorrect starting subtotal.")
    if after.lines != (retained,):
        return Assessment(
            Verdict.INCONCLUSIVE, Check.UNVERIFIED, "Removal or retained line was not confirmed."
        )
    expected = retained.quantity * retained.unit_paise
    if after.subtotal_paise == expected:
        return Assessment(
            Verdict.NOT_REPRODUCED, Check.PASS, "Subtotal matches the remaining line.", expected
        )
    if after.subtotal_paise == before.subtotal_paise:
        return Assessment(
            Verdict.REPRODUCED, Check.FAIL, "Subtotal stayed unchanged after removal.", expected
        )
    return Assessment(
        Verdict.INCONCLUSIVE,
        Check.FAIL,
        "Different discrepancy. The subtotal changed but the amount is wrong.",
        expected,
    )
