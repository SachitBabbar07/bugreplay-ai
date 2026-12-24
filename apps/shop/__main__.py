import argparse

import uvicorn

from .cart import Build
from .server import create_shop


def main() -> None:
    parser = argparse.ArgumentParser(description="Start an isolated synthetic shop on loopback.")
    parser.add_argument("--build", choices=list(Build), default=Build.REFERENCE)
    parser.add_argument("--port", type=int, default=8020)
    args = parser.parse_args()
    uvicorn.run(create_shop(Build(args.build)), host="127.0.0.1", port=args.port, ws="none")


if __name__ == "__main__":
    main()
