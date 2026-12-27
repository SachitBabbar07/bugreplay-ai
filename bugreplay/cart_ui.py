"""Browser operations shared by the cart runner and its standalone pytest export."""

from dataclasses import dataclass, field
from threading import Event as StopEvent
from time import monotonic

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Locator
from playwright.sync_api import TimeoutError as BrowserTimeout

from .plan import Add, Increase, RemoveLine
from .traffic import ShopTraffic
from .verification import Cart, EvidenceGap, Line, read_paise

CASE_SECONDS = 45
ACTION_SECONDS = 5
SETTLE_SECONDS = 4
PRODUCTS = {"laptop": "Field Laptop", "mouse": "Arc Mouse"}


class ControlError(Exception):
    """A required control is missing or ambiguous."""


class Cancelled(Exception):
    """Cancellation was requested before the case finished."""


class ActionTimeout(Exception):
    """The combined operations in a step exceeded the action budget."""


@dataclass
class CaseControl:
    cancel: StopEvent
    start: float = field(default_factory=monotonic)
    step_deadline: float | None = None

    def begin_step(self) -> None:
        self.step_deadline = monotonic() + ACTION_SECONDS
        self.checkpoint()

    def checkpoint(self) -> None:
        if self.cancel.is_set():
            raise Cancelled
        now = monotonic()
        if now - self.start >= CASE_SECONDS:
            raise TimeoutError
        if self.step_deadline is not None and now >= self.step_deadline:
            raise ActionTimeout


def observe(cart: Locator) -> Cart:
    rows = cart.locator('[data-testid^="line-"]')
    if rows.count() > len(PRODUCTS):
        raise EvidenceGap("Unexpected number of cart lines.")
    lines = []
    for row in rows.all():
        sku = (row.get_attribute("data-testid") or "").removeprefix("line-")
        if sku not in PRODUCTS:
            raise EvidenceGap("Unknown product in cart.")
        count = row.get_by_test_id("quantity").inner_text()
        if count not in {"1", "2", "3"}:
            raise EvidenceGap("Unreadable line quantity.")
        amount = read_paise(row.get_by_test_id("unit").inner_text())
        lines.append(Line(sku, int(count), amount))
    return Cart(tuple(lines), read_paise(cart.get_by_test_id("subtotal").inner_text()))


def _wait_visible(traffic: ShopTraffic, locator: Locator, control: CaseControl) -> bool:
    """Wait in short slices so cancellation is observed even when the UI never settles."""
    deadline = monotonic() + SETTLE_SECONDS
    while True:
        control.checkpoint()
        traffic.check()
        remaining = deadline - monotonic()
        if remaining <= 0:
            return False
        try:
            locator.wait_for(state="visible", timeout=min(200, remaining * 1000))
            return True
        except BrowserTimeout:
            continue


def _wait_for_render(
    traffic: ShopTraffic, cart: Locator, revision: int, control: CaseControl
) -> None:
    # Both signals must agree in a single observation, regardless of the price.
    ready = cart.and_(traffic.page.locator(f'[data-revision="{revision}"][aria-busy="false"]'))
    if not _wait_visible(traffic, ready, control):
        if revision == 0:
            raise BrowserError("Shop did not start")
        raise EvidenceGap("The cart did not settle after the update.")


def mutate(
    traffic: ShopTraffic,
    cart: Locator,
    step: Add | Increase | RemoveLine,
    revision: int,
    control: CaseControl,
) -> tuple[str, int]:
    product = PRODUCTS[step.sku]
    if isinstance(step, Add):
        scope = traffic.page.locator(f"article#{step.sku}")
        label = f"Add {product}"
        operation = "add"
    else:
        scope = cart.get_by_test_id(f"line-{step.sku}")
        label = f"Increase {product}" if isinstance(step, Increase) else f"Remove {product}"
        operation = "add" if isinstance(step, Increase) else "remove"
    button = scope.get_by_role("button", name=label, exact=True)
    matches = button.count()
    if matches == 0 and _wait_visible(traffic, button.first, control):
        matches = button.count()
    if matches != 1:
        raise ControlError(f"Expected one {label} control, found {matches}.")
    control.checkpoint()
    traffic.permit_click(operation, step.sku)
    with traffic.page.expect_response(traffic.origin + "/cart") as pending:
        button.click()
    result = pending.value
    traffic.check()
    if not result.ok:
        raise BrowserError("Cart mutation rejected")
    _wait_for_render(traffic, cart, revision, control)
    return label, result.status


def open_shop(traffic: ShopTraffic, cart: Locator, control: CaseControl) -> int:
    response = traffic.page.goto(traffic.origin + "/", wait_until="domcontentloaded")
    if response is None or not response.ok:
        raise BrowserError("Shop unavailable")
    _wait_for_render(traffic, cart, 0, control)
    if observe(cart) != Cart((), 0):
        raise EvidenceGap("The new cart was not empty.")
    return response.status
