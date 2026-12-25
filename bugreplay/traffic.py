"""Defense in depth for the process-owned synthetic shop only."""

import json

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Page, Request, Route, WebSocketRoute

from apps.shop.server import ShopBinding, require_live_origin


class ShopTraffic:
    """Permit a single page load and one corresponding POST per planned click."""

    def __init__(self, page: Page, binding: ShopBinding) -> None:
        self.page = page
        self.binding = binding
        self.origin = require_live_origin(binding)
        self.blocked = False
        self._pending: tuple[str, str] | None = None
        self._assets = {
            self.origin + "/": "document",
            self.origin + "/shop.css": "stylesheet",
            self.origin + "/shop.js": "script",
            self.origin + "/catalog": "fetch",
        }
        page.context.route("**/*", self._route)
        page.context.route_web_socket("**/*", self._deny_socket)
        page.on("popup", self._deny_popup)

    def _deny_popup(self, popup: Page) -> None:
        self.blocked = True
        popup.close()

    def _deny_socket(self, route: WebSocketRoute) -> None:
        self.blocked = True
        route.close()

    def check(self) -> None:
        if self.blocked or self.page.url != self.origin + "/":
            self.blocked = True
            raise BrowserError("Unexpected browser traffic.")

    def permit_click(self, action: str, sku: str) -> None:
        self.check()
        if self._pending is not None:
            raise BrowserError("An earlier cart update was not acknowledged.")
        self._pending = (action, sku)

    def _allowed(self, request: Request) -> bool:
        if self.blocked or request.redirected_from or request.frame != self.page.main_frame:
            return False
        if request.method == "GET":
            return self._assets.pop(request.url, None) == request.resource_type
        if (
            request.method != "POST"
            or request.resource_type != "fetch"
            or request.url != self.origin + "/cart"
            or self._pending is None
        ):
            return False
        body = request.post_data_buffer or b""
        if len(body) > 512:
            return False
        try:
            payload = json.loads(body)
        except ValueError:
            return False
        if not isinstance(payload, dict) or set(payload) != {"action", "sku", "items"}:
            return False
        if (payload["action"], payload["sku"]) != self._pending:
            return False
        self._pending = None
        return True

    def _route(self, route: Route) -> None:
        try:
            if require_live_origin(self.binding) == self.origin and self._allowed(route.request):
                # Never let an allowed request carry the browser through an unchecked redirect.
                result = route.fetch(max_redirects=0, max_retries=0, timeout=4000)
                if not 300 <= result.status < 400:
                    route.fulfill(response=result)
                    return
        except BrowserError:
            route.abort("failed")
            return
        except ValueError:
            # The shop was stopped while a request was in flight.
            self.blocked = True
            route.abort("aborted")
            return
        self.blocked = True
        route.abort("blockedbyclient")
