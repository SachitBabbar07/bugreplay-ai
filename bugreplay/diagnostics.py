"""Allowlisted browser signals for synthetic cases. Never serialize Playwright objects."""

from dataclasses import dataclass, field

from playwright.sync_api import ConsoleMessage, Page, Response

MAX_RESPONSES = 16


@dataclass(frozen=True)
class ResponseStatus:
    endpoint: str
    status: int


@dataclass
class Diagnostics:
    crashed: bool = False
    console_warnings: int = 0
    console_errors: int = 0
    page_errors: int = 0
    responses: list[ResponseStatus] = field(default_factory=list)
    responses_truncated: bool = False

    def attach(self, page: Page, origin: str) -> None:
        endpoints = {origin + "/" + path: path for path in ("catalog", "cart")}

        def on_response(response: Response) -> None:
            endpoint = endpoints.get(response.url)
            if endpoint is None:
                return
            if len(self.responses) >= MAX_RESPONSES:
                self.responses_truncated = True
                return
            self.responses.append(ResponseStatus(endpoint, response.status))

        def on_console(message: ConsoleMessage) -> None:
            if message.type == "warning":
                self.console_warnings += 1
            elif message.type == "error":
                self.console_errors += 1

        def on_error(_error: object) -> None:
            self.page_errors += 1

        def on_crash(_page: Page) -> None:
            self.crashed = True

        page.on("response", on_response)
        page.on("console", on_console)
        page.on("pageerror", on_error)
        page.on("crash", on_crash)
