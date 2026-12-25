from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from socket import socket
from threading import Thread
from time import monotonic, sleep

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .cart import CATALOG, Build, Mutation, change_cart

STATIC = Path(__file__).with_name("static")
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; "
        "form-action 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
}


def create_shop(build: Build) -> FastAPI:
    app = FastAPI(openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers=HEADERS)

    @app.get("/shop.css")
    def css() -> FileResponse:
        return FileResponse(STATIC / "shop.css", headers=HEADERS)

    @app.get("/shop.js")
    def script() -> FileResponse:
        return FileResponse(STATIC / "shop.js", media_type="text/javascript", headers=HEADERS)

    @app.get("/catalog")
    def catalog() -> dict:
        return {"products": CATALOG, "compact": build == Build.ALTERNATIVE}

    @app.post("/cart")
    def mutate(request: Mutation) -> dict:
        try:
            items, subtotal = change_cart(build, request)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"items": items, "subtotal": subtotal}

    return app


class ShopBinding:
    """Process-local identity. A URL or a newly constructed token grants no access."""

    __slots__ = ()


_active_shops: dict[ShopBinding, str] = {}


def require_live_origin(binding: ShopBinding) -> str:
    origin = _active_shops.get(binding) if type(binding) is ShopBinding else None
    if origin is None:
        raise ValueError("Expected a live synthetic shop binding.")
    return origin


@contextmanager
def live_shop(build: Build) -> Iterator[ShopBinding]:
    """Keep the OS-assigned port reserved between binding and server startup."""
    with socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(create_shop(build), access_log=False, log_config=None, ws="none")
        )
        worker = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        binding = ShopBinding()
        worker.start()
        try:
            deadline = monotonic() + 8
            while not server.started:
                if not worker.is_alive() or monotonic() >= deadline:
                    raise RuntimeError("Local shop did not start.")
                sleep(0.02)
            _active_shops[binding] = f"http://127.0.0.1:{sock.getsockname()[1]}"
            yield binding
        finally:
            _active_shops.pop(binding, None)
            server.should_exit = True
            worker.join(timeout=5)
            if worker.is_alive():
                raise RuntimeError("Local shop did not stop cleanly.")
