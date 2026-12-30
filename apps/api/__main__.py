"""Run the demo control plane only on its configured loopback address."""

import uvicorn

from bugreplay.storage import connect_lab

from .server import HOST, PORT, create_api


def main() -> None:
    try:
        engine = connect_lab()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    try:
        uvicorn.run(
            create_api(engine),
            host=HOST,
            port=PORT,
            ws="none",
            proxy_headers=False,
            access_log=False,
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
