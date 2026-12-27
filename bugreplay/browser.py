"""Interpret reviewed actions against a live, process-owned test shop."""

from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Event as StopEvent
from time import monotonic
from typing import assert_never

from playwright.sync_api import Browser, BrowserContext, Page, Playwright
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import TimeoutError as BrowserTimeout

from apps.shop.server import ShopBinding, require_live_origin

from . import cart_ui
from .cart_ui import ActionTimeout, Cancelled, CaseControl, ControlError
from .diagnostics import Diagnostics
from .plan import Add, CartPlan, Increase, OpenShop, ReadCart, RemoveLine, VerifyRemoval
from .traffic import ShopTraffic
from .verification import (
    Assessment,
    Cart,
    Check,
    EvidenceGap,
    Verdict,
    assess_removal,
)

FRAME_BUDGET_BYTES = 8 * 1024 * 1024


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
    stop_code: str | None = None
    diagnostics: Diagnostics = field(default_factory=Diagnostics)
    elapsed_ms: int = 0

    def stop(self, code: str, reason: str, verdict: Verdict = Verdict.EXECUTION_FAILED) -> None:
        self.stop_code = code
        self.assessment = Assessment(verdict, Check.UNVERIFIED, reason)


def _capture(page: Page, folder: Path, leg: Leg, name: str) -> None:
    try:
        frame = page.screenshot(animations="disabled", full_page=False, timeout=2000)
        if leg.frame_bytes + len(frame) > FRAME_BUDGET_BYTES:
            leg.warnings.append(f"Skipped {name} because it would exceed the screenshot limit.")
            return
        (folder / name).write_bytes(frame)
        leg.frame_bytes += len(frame)
        leg.frames.append(name)
    except (BrowserError, OSError):
        leg.warnings.append("An optional frame could not be saved.")


def _journey(
    traffic: ShopTraffic, plan: CartPlan, folder: Path, leg: Leg, control: CaseControl
) -> None:
    page = traffic.page
    cart = page.get_by_role("region", name="Shopping cart", exact=True)
    revision = 0
    readings: dict[int, Cart] = {}
    for number, step in enumerate(plan.steps, start=1):
        leg.stopped_at_step = number
        control.begin_step()
        status = None
        if isinstance(step, OpenShop):
            label, status = "Open fresh shop", cart_ui.open_shop(traffic, cart, control)
        elif isinstance(step, Add | Increase | RemoveLine):
            revision += 1
            label, status = cart_ui.mutate(traffic, cart, step, revision, control)
        elif isinstance(step, ReadCart):
            traffic.check()
            snapshot = readings[number] = cart_ui.observe(cart)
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
        control.checkpoint()
        elapsed = round((monotonic() - control.start) * 1000)
        leg.events.append(Event(number, label, datetime.now(UTC).isoformat(), elapsed, status))
        leg.stopped_at_step = None


def _close(resource: Browser | BrowserContext, leg: Leg) -> None:
    try:
        resource.close()
    except BrowserError:
        leg.warnings.append("Browser cleanup could not be confirmed.")
        if leg.stop_code is None:
            leg.stop("cleanup_failed", "Browser cleanup failed.")


def measure(
    playwright: Playwright,
    binding: ShopBinding,
    plan: CartPlan,
    folder: Path,
    *,
    cancel: StopEvent | None = None,
) -> Leg:
    """Validate both inputs before creating a run directory or launching Chromium."""
    plan = CartPlan.model_validate(plan)
    require_live_origin(binding)
    control = CaseControl(cancel if cancel is not None else StopEvent())
    leg = Leg(plan.quantity, plan.digest)
    traffic = None
    with ExitStack() as cleanup:
        try:
            control.checkpoint()
            folder.mkdir(parents=True, exist_ok=False)
            browser = playwright.chromium.launch(
                chromium_sandbox=True, timeout=12000, handle_sigint=False
            )
            cleanup.callback(_close, browser, leg)
            control.checkpoint()
            leg.browser_version = browser.version
            context = browser.new_context(
                viewport={"width": 1200, "height": 730},
                locale="en-IN",
                timezone_id="Asia/Kolkata",
                service_workers="block",
                accept_downloads=False,
                permissions=[],
            )
            cleanup.callback(_close, context, leg)
            context.set_default_timeout(4500)
            traffic = ShopTraffic(context.new_page(), binding)
            leg.diagnostics.attach(traffic.page, traffic.origin)
            _journey(traffic, plan, folder, leg, control)
            control.checkpoint()
        except Cancelled:
            pass  # Finalize cancellation after cleanup, including requests during teardown.
        except ActionTimeout:
            leg.stop("action_timeout", "The action exceeded its time budget.")
        except TimeoutError:
            leg.stop("case_timeout", "The case exceeded its time budget.")
        except EvidenceGap as exc:
            leg.stop("evidence_gap", str(exc), Verdict.INCONCLUSIVE)
        except ControlError as exc:
            leg.stop("control_mismatch", str(exc))
        except BrowserTimeout:
            leg.stop("operation_timeout", "A browser operation timed out.")
        except BrowserError:
            leg.stop("browser_error", "A browser operation failed.")

        if (
            leg.stop_code in {"control_mismatch", "evidence_gap"}
            and traffic is not None
            and not traffic.blocked
            and traffic.page.url == traffic.origin + "/"
            and not leg.diagnostics.crashed
            and not traffic.page.is_closed()
            and not control.cancel.is_set()
        ):
            _capture(traffic.page, folder, leg, "failure.png")

    if control.cancel.is_set():
        leg.stop("cancelled", "Cancellation requested.", Verdict.CANCELLED)
    elif traffic and traffic.blocked:
        leg.stop("traffic_blocked", "Blocked unexpected shop traffic.")
    elif leg.diagnostics.crashed:
        leg.stop("page_crashed", "The Chromium page crashed.")
    leg.elapsed_ms = round((monotonic() - control.start) * 1000)
    return leg
