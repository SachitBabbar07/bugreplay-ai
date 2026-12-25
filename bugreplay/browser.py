"""Interpret reviewed actions against a live, process-owned test shop."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import assert_never

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Locator, Page, Playwright, expect

from apps.shop.server import ShopBinding, require_live_origin

from .plan import Add, CartPlan, Increase, OpenShop, ReadCart, RemoveLine, VerifyRemoval
from .traffic import ShopTraffic
from .verification import (
    Assessment,
    Cart,
    Check,
    EvidenceGap,
    Line,
    Verdict,
    assess_removal,
    read_paise,
)

FRAME_BUDGET_BYTES = 8 * 1024 * 1024
PRODUCTS = {"laptop": "Field Laptop", "mouse": "Arc Mouse"}


class ControlError(Exception):
    """A required control is missing or ambiguous."""


@dataclass(frozen=True)
class Event:
    step: int
    action: str
    at: str
    elapsed_ms: int
    http_status: int | None = None


@dataclass
class Leg:
    quantity: int
    plan_digest: str
    events: list[Event] = field(default_factory=list)
    frames: list[str] = field(default_factory=list)
    frame_bytes: int = 0
    warnings: list[str] = field(default_factory=list)
    before: Cart | None = None
    after: Cart | None = None
    assessment: Assessment | None = None
    browser_version: str | None = None
    stopped_at_step: int | None = None
    elapsed_ms: int = 0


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


def _capture(page: Page, folder: Path, leg: Leg, name: str) -> None:
    try:
        frame = page.screenshot(animations="disabled", full_page=False)
        if leg.frame_bytes + len(frame) > FRAME_BUDGET_BYTES:
            leg.warnings.append(f"Skipped {name} because it would exceed the screenshot limit.")
            return
        (folder / name).write_bytes(frame)
        leg.frame_bytes += len(frame)
        leg.frames.append(name)
    except (BrowserError, OSError):
        leg.warnings.append("An optional frame could not be saved.")


def _mutate(
    traffic: ShopTraffic, cart: Locator, step: Add | Increase | RemoveLine, revision: int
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
    if matches != 1:
        raise ControlError(f"Expected one {label} control, found {matches}.")
    traffic.permit_click(operation, step.sku)
    with traffic.page.expect_response(traffic.origin + "/cart") as pending:
        button.click()
    result = pending.value
    traffic.check()
    if not result.ok:
        raise BrowserError("Cart mutation rejected")
    # Wait for an acknowledged render, never for the expected money value.
    try:
        expect(cart).to_have_attribute("data-revision", str(revision), timeout=4000)
        expect(cart).to_have_attribute("aria-busy", "false", timeout=4000)
    except AssertionError as exc:
        raise EvidenceGap("The cart did not settle after the update.") from exc
    return label, result.status


def _journey(traffic: ShopTraffic, plan: CartPlan, folder: Path, leg: Leg, start: float) -> None:
    page = traffic.page
    cart = page.get_by_role("region", name="Shopping cart", exact=True)
    revision = 0
    readings: dict[int, Cart] = {}
    for number, step in enumerate(plan.steps, start=1):
        leg.stopped_at_step = number
        status = None
        if isinstance(step, OpenShop):
            response = page.goto(traffic.origin + "/", wait_until="domcontentloaded")
            if response is None or not response.ok:
                raise BrowserError("Shop unavailable")
            expect(cart).to_have_attribute("data-revision", "0", timeout=4000)
            if observe(cart) != Cart((), 0):
                raise EvidenceGap("The new cart was not empty.")
            label, status = "Open fresh shop", response.status
        elif isinstance(step, Add | Increase | RemoveLine):
            revision += 1
            label, status = _mutate(traffic, cart, step, revision)
        elif isinstance(step, ReadCart):
            traffic.check()
            snapshot = readings[number] = observe(cart)
            if leg.before is None:
                leg.before = snapshot
                label = "Read initial rows and subtotal"
                _capture(page, folder, leg, "before.png")
            else:
                leg.after = snapshot
                label = "Read remaining rows and subtotal"
                _capture(page, folder, leg, "after.png")
        elif isinstance(step, VerifyRemoval):
            leg.assessment = assess_removal(
                readings[step.before_step], readings[step.after_step], plan.quantity
            )
            label = "Verify subtotal and reported symptom"
        else:
            assert_never(step)
        traffic.check()
        elapsed = round((monotonic() - start) * 1000)
        leg.events.append(Event(number, label, datetime.now(UTC).isoformat(), elapsed, status))
        leg.stopped_at_step = None


def measure(playwright: Playwright, binding: ShopBinding, plan: CartPlan, folder: Path) -> Leg:
    """Validate both inputs before creating a run directory or launching Chromium."""
    plan = CartPlan.model_validate(plan)
    require_live_origin(binding)
    folder.mkdir(parents=True, exist_ok=False)
    start = monotonic()
    leg = Leg(plan.quantity, plan.digest)
    traffic = None
    try:
        browser = playwright.chromium.launch(chromium_sandbox=True, timeout=12000)
        try:
            leg.browser_version = browser.version
            context = browser.new_context(
                viewport={"width": 1200, "height": 730},
                locale="en-IN",
                timezone_id="Asia/Kolkata",
                service_workers="block",
                accept_downloads=False,
                permissions=[],
            )
            try:
                context.set_default_timeout(4500)
                traffic = ShopTraffic(context.new_page(), binding)
                _journey(traffic, plan, folder, leg, start)
            finally:
                context.close()
        finally:
            browser.close()
    except EvidenceGap as exc:
        leg.assessment = Assessment(Verdict.INCONCLUSIVE, Check.UNVERIFIED, str(exc))
    except ControlError as exc:
        leg.assessment = Assessment(Verdict.EXECUTION_FAILED, Check.UNVERIFIED, str(exc))
    except (BrowserError, AssertionError) as exc:
        leg.assessment = Assessment(
            Verdict.EXECUTION_FAILED,
            Check.UNVERIFIED,
            f"Browser operation failed after {len(leg.events)} events ({type(exc).__name__}).",
        )
    if traffic and traffic.blocked:
        leg.assessment = Assessment(
            Verdict.EXECUTION_FAILED, Check.UNVERIFIED, "Blocked unexpected shop traffic."
        )
    leg.elapsed_ms = round((monotonic() - start) * 1000)
    return leg
