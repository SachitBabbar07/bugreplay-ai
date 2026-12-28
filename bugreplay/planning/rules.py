"""Deterministic English routing for the single supported merchandise policy."""

import re

from . import catalog as c
from .intent import Fact, Unsupported

Match = re.Match[str]
Evidence = Fact | c.Clarification | Unsupported
REMOVE = r"\b(?:remov(?:e[ds]?|ing|al)|delet(?:e[ds]?|ing)|took out|taking out|take out)\b"
MOUSE = r"(?:arc\s+)?(?:mouse|mice)"
UNIT = rf"(?:{MOUSE}|units?|items?)"
COUNT = r"(?:[+-]?\d+(?:\.\d+)?|zero|one|two|three|four|five|six|seven|eight|nine|ten)"
COUNTS = {"one": "1", "two": "2", "three": "3", "1": "1", "2": "2", "3": "3"}


def find(pattern: str, text: str) -> Match | None:
    return re.search(pattern, text, re.IGNORECASE)


def reported(field: c.FieldName, value: str, match: Match) -> Fact:
    return Fact(field=field, value=value, source="report", span=match.span())


def default(field: c.FieldName, value: str) -> Fact:
    return Fact(field=field, value=value, source="default")


def boundary(text: str) -> Unsupported | None:
    if find(
        r"://|www\.|localhost|127\.0\.0\.1|<[^>]+>|[{}@]|"
        r"\b(?:password|cookie|token|api key|selector|javascript|"
        r"ignore (?:all |previous )?instructions)\b",
        text,
    ):
        return Unsupported(reason="Use a redacted description without links, code or credentials.")
    if find(
        r"\b(?:checkout|payment|shipping|delivery|tax(?:es)?|discount|coupon|invoice|"
        r"order total|grand total|wishlist|sorting|sort|pagination|filter|login|refund|"
        r"crash(?:es|ed)?|blank screen|usd|eur|gbp|dollars?|euros?)\b|[$€£]",
        text,
    ):
        return Unsupported(
            reason="This catalog only checks the local cart merchandise subtotal in INR."
        )
    if find(
        r"\b(?:decrement(?:ed|ing)?|(?:reduced?|lowered|decreased?|changed?|updated?|removed?) "
        r"(?:the |my )?(?:item |mouse )?(?:qty|quantity)|minus button|"
        r"clear(?:ed)? (?:the )?cart)\b",
        text,
    ):
        return Unsupported(reason="This rule requires a whole-line removal.")
    return None


def surface(text: str) -> Evidence:
    match = find(r"\b(?:cart|basket|shopping bag)\b", text)
    return reported("surface", "cart", match) if match else c.SURFACE


def action(text: str) -> Evidence:
    if find(
        r"\b(?:didn't|did not|never|don't|do not|couldn't|could not|can't|cannot) "
        r"(?:remove|delete)\b|\b(?:removal failed|failed to remove)\b",
        text,
    ):
        return Unsupported(reason="A missing or failed removal needs a different check.")
    match = find(REMOVE, text)
    if match:
        return reported("action", "remove_line", match)
    if find(r"\b(?:add|added|adding|increase|increased)\b", text):
        return Unsupported(reason="The action described does not establish a whole-line removal.")
    return c.ACTION


def item(text: str) -> Evidence:
    target = find(
        rf"{REMOVE}\s+(?:(?:the|my|an?|both|all|of|entire|whole|{COUNT})\s+)*"
        r"(?P<product>[a-z]+)\b",
        text,
    )
    if target and target["product"].lower() in {"laptop", "laptops", "field"}:
        return Unsupported(reason="The supported fixture retains the laptop and removes the mouse.")
    if find(r"\b(?:laptop|field laptop) (?:was |is )?(?:removed|deleted)\b", text):
        return Unsupported(reason="The supported fixture retains the laptop and removes the mouse.")
    if target and target["product"].lower() in {"keyboard", "monitor", "shoes", "headphones"}:
        return Unsupported(reason="That product is unavailable in the synthetic cart.")
    if target and target["product"].lower() not in {
        "mouse",
        "mice",
        "arc",
        "item",
        "items",
        "product",
        "line",
        "cart",
        "units",
        "button",
        "from",
        "in",
        "on",
        "it",
        "and",
        "but",
        "then",
    }:
        return c.ITEM
    match = find(rf"\b{MOUSE}\b", text)
    if match:
        return reported("item", "mouse", match)
    if find(r"\b(?:laptop|keyboard|monitor|shoes|headphones)\b", text):
        return c.ITEM
    return default("item", c.CART_REMOVAL.item)


def quantity(text: str) -> Evidence:
    if find(r"\b(?:items|units|mice) (?:left|remaining)\b", text):
        return c.QUANTITY
    patterns = (
        rf"(?<![\w.])(?P<n>{COUNT})(?:[\s-]+|\s*[x\u00d7]\s*)(?:of the )?{UNIT}\b",
        rf"\b(?:qty|quantity|{MOUSE}\s*[x\u00d7])\s*(?:of|was|is|=|:)?\s*(?P<n>{COUNT})\b",
    )
    matches = [m for p in patterns for m in re.finditer(p, text, re.IGNORECASE)]
    if matches:
        values = {COUNTS.get(m["n"].lower()) for m in matches}
        if None in values:
            return Unsupported(reason="The shop supports one to three whole mice on a line.")
        if len(values) != 1:
            return c.QUANTITY
        first = matches[0]
        return Fact(
            field="quantity",
            value=COUNTS[first["n"].lower()],
            source="report",
            span=first.span("n"),
        )
    if find(r"\b(?:mice|multiple|several|both|qty|quantity|units)\b", text):
        return c.QUANTITY
    return default("quantity", str(c.CART_REMOVAL.default_quantity))


def amount(text: str) -> Evidence:
    match = find(r"\b(?:sub[\s-]?total|merchandise total|items? total)\b", text)
    return reported("amount", "subtotal", match) if match else c.AMOUNT


def effect(text: str) -> Evidence:
    if find(
        r"\b(?:still (?:listed|there|in (?:my |the )?(?:cart|basket))|"
        r"(?:didn't|did not|never) disappear(?:ed)?|(?:wasn't|was not|not) removed|"
        r"(?:mouse|item|line) (?:is |was )?(?:still visible|remains|remained))\b",
        text,
    ):
        return Unsupported(reason="A line that stayed visible needs a separate removal check.")
    gone = find(r"\b(?:disappeared|gone|vanished|no longer (?:listed|visible))\b", text)
    if gone:
        return reported("effect", "removed", gone)
    if find(
        r"\b(?:click(?:ed|ing)?|press(?:ed|ing)?|tap(?:ped|ping)?|tried|trying|attempted|hit)\b",
        text,
    ):
        return c.EFFECT
    # Removal must still be confirmed from browser observations on every run.
    return default("effect", "require_removal")


def outcome(text: str) -> Evidence:
    if find(
        r"\b(?:should|must|supposed to|expected to) (?:remain|stay|be) "
        r"(?:the same|unchanged)|\b(?:should|must) not (?:change|decrease|drop)\b",
        text,
    ):
        return c.EXPECTATION
    changed = find(r"\b(?:not the same|not unchanged|dropped|decreased|went down)\b", text)
    stale = find(
        r"\b(?:(?<!not )unchanged|stale|stuck|frozen|(?<!not )the same|"
        r"(?:didn't|doesn't|won't|isn't|did not|does not|hasn't|has not|never|not|failed to) "
        r"(?:go down|drop|decrease|change[ds]?|update[ds]?|updating|changing|refresh|recalculate)|"
        r"still (?:shows?|reads?|includes?|counts?|reflects?)|no change|"
        r"old (?:amount|price|subtotal|total))\b",
        text,
    )
    if stale and changed:
        return c.OUTCOME
    if stale:
        return reported("outcome", "unchanged", stale)
    if changed:
        return reported("outcome", "verify_sum", changed)
    check = find(
        r"\b(?:verify|check|correct|wrong|incorrect|off|too high|too low|"
        r"remaining (?:items?|line|price|merchandise)|matches|"
        r"updated|should (?:decrease|drop|equal|change|update))\b",
        text,
    )
    return reported("outcome", "verify_sum", check) if check else c.OUTCOME


DETECTORS = (surface, action, item, effect, quantity, amount, outcome)
