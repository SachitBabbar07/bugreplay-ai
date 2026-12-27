"""Local-only target binding and a narrow, machine-readable pytest result."""

import json
from contextlib import ExitStack
from pathlib import Path

import pytest
from cart_case.plan import MAX_PLAN_BYTES, parse_plan
from cart_case.traffic import ShopTraffic
from playwright.sync_api import sync_playwright

from apps.shop.cart import Build
from apps.shop.server import live_shop

ROOT = Path(__file__).parent


def pytest_addoption(parser):
    parser.addoption("--shop-build", choices=list(Build), required=True)
    parser.addoption("--record-cart-result", action="store_true")


@pytest.fixture
def plan():
    with (ROOT / "case.json").open("rb") as stream:
        case = parse_plan(stream.read(MAX_PLAN_BYTES + 1))
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    if case.digest != manifest["plan_sha256"] or case.rule != manifest["assertion_id"]:
        pytest.fail("The case does not match the exported plan.")
    return case


@pytest.fixture
def shop(request, plan):
    # Resolve the alias here. The test receives only a restricted browser session.
    build = Build(request.config.getoption("--shop-build"))
    with live_shop(build) as binding, sync_playwright() as pw, ExitStack() as cleanup:
        browser = pw.chromium.launch(chromium_sandbox=True, timeout=12000)
        cleanup.callback(browser.close)
        context = browser.new_context(
            viewport={"width": 1200, "height": 730},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
            service_workers="block",
            accept_downloads=False,
            permissions=[],
        )
        cleanup.callback(context.close)
        context.set_default_timeout(4500)
        traffic = ShopTraffic(context.new_page(), binding)
        yield traffic
        traffic.check()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if not item.config.getoption("--record-cart-result"):
        return report
    if report.when == "call" and item.name == "test_retained_sum":
        case = item.funcargs["plan"]
        values = dict(report.user_properties)
        if report.passed:
            outcome = "passed"
        elif (
            report.failed and call.excinfo and call.excinfo.type is item.module.RetainedSumMismatch
        ):
            outcome = "assertion_failed"
        else:
            outcome = "execution_error"
        item.cart_result = {
            "outcome": outcome,
            "test_id": item.nodeid,
            "assertion_id": case.rule,
            "plan_sha256": case.digest,
            "expected_paise": values.get("expected_paise"),
            "observed_paise": values.get("observed_paise"),
        }
    if report.when == "teardown" and report.passed and hasattr(item, "cart_result"):
        (ROOT / "result.json").write_text(json.dumps(item.cart_result), encoding="utf-8")
    return report
