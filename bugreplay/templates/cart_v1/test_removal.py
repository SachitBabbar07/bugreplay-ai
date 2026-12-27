"""A whole-line removal must leave the sum of the retained merchandise."""

from threading import Event

from cart_case.cart_ui import CaseControl, mutate, observe, open_shop
from cart_case.plan import Add, Increase, OpenShop, ReadCart, RemoveLine, VerifyRemoval


class RetainedSumMismatch(AssertionError):
    """Only the final subtotal comparison can raise this failure."""


def test_retained_sum(plan, shop, record_property):
    cart = shop.page.get_by_role("region", name="Shopping cart", exact=True)
    control = CaseControl(Event())
    readings = {}
    revision = 0
    for number, step in enumerate(plan.steps, start=1):
        control.begin_step()
        if isinstance(step, OpenShop):
            open_shop(shop, cart, control)
        elif isinstance(step, Add | Increase | RemoveLine):
            revision += 1
            mutate(shop, cart, step, revision, control)
        elif isinstance(step, ReadCart):
            readings[number] = observe(cart)
        elif isinstance(step, VerifyRemoval):
            before = readings[step.before_step]
            after = readings[step.after_step]
        else:
            raise ValueError("Unsupported cart operation.")
        shop.check()
        control.checkpoint()

    # A bad starting cart or unconfirmed removal is a separate failure.
    lines = {line.sku: line for line in before.lines}
    assert len(before.lines) == 2 and set(lines) == {"laptop", "mouse"}
    assert lines["laptop"].quantity == 1
    assert lines["mouse"].quantity == plan.quantity
    assert all(line.unit_paise > 0 for line in before.lines)
    assert before.subtotal_paise == sum(line.unit_paise * line.quantity for line in before.lines)
    assert after.lines == (lines["laptop"],)

    expected = sum(line.unit_paise * line.quantity for line in after.lines)
    observed = after.subtotal_paise
    record_property("expected_paise", expected)
    record_property("observed_paise", observed)
    if observed != expected:
        raise RetainedSumMismatch(f"Expected {expected} paise after removal, observed {observed}.")
