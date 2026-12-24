"""First reviewed browser journey. Only a locally bound synthetic shop is supported."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Locator, Page, Playwright, Route, expect
from playwright.sync_api import Error as BrowserError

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


@dataclass(frozen=True)
class Event:
    action: str
    at: str
    elapsed_ms: int
    http_status: int | None = None


@dataclass
class Leg:
    quantity: int
    events: list[Event] = field(default_factory=list)
    frames: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    before: Cart | None = None
    after: Cart | None = None
    assessment: Assessment | None = None
    browser_version: str | None = None
    elapsed_ms: int = 0


def restrict_requests(context: BrowserContext, origin: str, denied: list[str]) -> None:
    parsed = urlsplit(origin)
    if parsed.port is None or origin != f"http://127.0.0.1:{parsed.port}":
        raise ValueError("Expected the synthetic shop's loopback binding.")
    allowed = {("GET", origin + path) for path in ("/", "/shop.css", "/shop.js", "/catalog")} | {
        ("POST", origin + "/cart")
    }

    def handle(route: Route) -> None:
        request = route.request
        if (request.method, request.url) in allowed and request.redirected_from is None:
            route.continue_()
        else:
            denied.append("Unexpected browser request.")
            route.abort()

    context.route("**/*", handle)
    context.route_web_socket("**/*", lambda ws: ws.close())


def observe(cart: Locator) -> Cart:
    rows = cart.locator('[data-testid^="line-"]')
    lines = []
    for row in rows.all():
        sku = (row.get_attribute("data-testid") or "").removeprefix("line-")
        count = row.get_by_test_id("quantity").inner_text()
        if count not in {"1", "2", "3"}:
            raise EvidenceGap("Unreadable line quantity.")
        amount = read_paise(row.get_by_test_id("unit").inner_text())
        lines.append(Line(sku, int(count), amount))
    return Cart(tuple(lines), read_paise(cart.get_by_test_id("subtotal").inner_text()))


def _capture(page: Page, folder: Path, leg: Leg, name: str) -> None:
    try:
        page.screenshot(path=folder / name, animations="disabled", full_page=True)
        leg.frames.append(name)
    except (BrowserError, OSError):
        leg.warnings.append("An optional frame could not be saved.")


def _journey(
    page: Page, origin: str, folder: Path, leg: Leg, record: Callable[[str, int | None], None]
) -> None:
    cart = page.get_by_role("region", name="Shopping cart")
    response = page.goto(origin + "/", wait_until="domcontentloaded")
    if response is None or not response.ok:
        raise BrowserError("Shop unavailable")
    expect(cart).to_have_attribute("data-revision", "0", timeout=4000)
    record("Open fresh shop", response.status)
    if observe(cart) != Cart((), 0):
        raise EvidenceGap("The new cart was not empty.")

    actions = ["Add Field Laptop", "Add Arc Mouse"]
    actions.extend(["Increase Arc Mouse"] * (leg.quantity - 1))
    actions.append("Remove Arc Mouse")
    for revision, action in enumerate(actions, start=1):
        if action == "Remove Arc Mouse":
            leg.before = observe(cart)
            _capture(page, folder, leg, "before.png")
        button = page.get_by_role("button", name=action, exact=True)
        with page.expect_response(origin + "/cart") as pending:
            button.click()
        result = pending.value
        record(action, result.status)
        if not result.ok:
            raise BrowserError("Cart mutation rejected")
        # Wait for an acknowledged render, never for the expected money value.
        try:
            expect(cart).to_have_attribute("data-revision", str(revision), timeout=4000)
            expect(cart).to_have_attribute("aria-busy", "false", timeout=4000)
        except AssertionError as exc:
            raise EvidenceGap("The cart did not settle after the update.") from exc

    leg.after = observe(cart)
    _capture(page, folder, leg, "after.png")
    record("Read remaining rows and subtotal", None)


def measure(playwright: Playwright, origin: str, quantity: int, folder: Path) -> Leg:
    """Measure one leg. The shop implementation identifier never enters the checker."""
    if type(quantity) is not int or quantity not in {1, 2, 3}:
        raise ValueError("Use a whole quantity from 1 to 3.")
    folder.mkdir(parents=True, exist_ok=False)
    start = monotonic()
    leg = Leg(quantity)
    denied: list[str] = []

    def elapsed() -> int:
        return round((monotonic() - start) * 1000)

    def record(action: str, status: int | None) -> None:
        leg.events.append(Event(action, datetime.now(UTC).isoformat(), elapsed(), status))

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
                restrict_requests(context, origin, denied)
                context.set_default_timeout(4500)
                _journey(context.new_page(), origin, folder, leg, record)
            finally:
                context.close()
        finally:
            browser.close()
        if leg.before is None or leg.after is None:
            raise EvidenceGap("Missing cart observation.")
        leg.assessment = assess_removal(leg.before, leg.after, quantity)
    except EvidenceGap as exc:
        leg.assessment = Assessment(Verdict.INCONCLUSIVE, Check.UNVERIFIED, str(exc))
    except (BrowserError, AssertionError) as exc:
        leg.assessment = Assessment(
            Verdict.EXECUTION_FAILED,
            Check.UNVERIFIED,
            f"Browser operation failed after {len(leg.events)} events ({type(exc).__name__}).",
        )
    if denied:
        leg.assessment = Assessment(Verdict.EXECUTION_FAILED, Check.UNVERIFIED, denied[0])
    leg.elapsed_ms = elapsed()
    return leg
