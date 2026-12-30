"""Run BugReplay against a disposable, password-protected loopback PostgreSQL cluster."""

import argparse
import os
import secrets
import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

ROOT = Path(__file__).resolve().parents[1]


def _bin() -> Path:
    configured = os.environ.get("PGBIN")
    folder = Path(configured) if configured else ROOT / "private/pgsql/bin"
    suffix = ".exe" if os.name == "nt" else ""
    if not all((folder / (exe + suffix)).is_file() for exe in ("initdb", "pg_ctl", "postgres")):
        raise SystemExit("Set PGBIN to the PostgreSQL bin directory. See docs/API.md.")
    return folder.resolve()


@contextmanager
def cluster():
    tools = _bin()
    with TemporaryDirectory(prefix="bugreplay-pg-") as tmp:
        root = Path(tmp)
        data = root / "data"
        password = secrets.token_hex(32)
        pwfile = root / "password"
        pwfile.write_text(password, encoding="ascii")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}

        def pg(command: str, *args: str) -> None:
            suffix = ".exe" if os.name == "nt" else ""
            subprocess.run(
                [tools / (command + suffix), "-D", data, *args],
                env=env,
                check=True,
                stdout=subprocess.DEVNULL,
            )

        pg(
            "initdb",
            "-U",
            "lab",
            "-A",
            "scram-sha-256",
            "--no-locale",
            "-E",
            "UTF8",
            "--pwfile",
            str(pwfile),
        )
        pwfile.unlink()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        options = f"-h 127.0.0.1 -p {port}"
        if os.name != "nt":
            options += " -k ''"
        try:
            pg("pg_ctl", "-l", str(root / "server.log"), "-o", options, "-w", "start")
            yield f"postgresql+psycopg://lab:{password}@127.0.0.1:{port}/postgres"
        finally:
            if (data / "postmaster.pid").exists():
                pg("pg_ctl", "-w", "-m", "fast", "stop")
            # Windows can release PostgreSQL file handles just after the process exits.
            if os.name == "nt":
                sleep(0.3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("test", "serve"))
    args = parser.parse_args()
    with cluster() as url:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
        env["BUGREPLAY_DATABASE_URL"] = url

        def run(*argv: str) -> None:
            result = subprocess.run([sys.executable, "-m", *argv], env=env, cwd=ROOT, check=False)
            if result.returncode:
                raise SystemExit(result.returncode)

        run("alembic", "upgrade", "head")
        run("alembic", "check")
        if args.mode == "test":
            env["BUGREPLAY_TEST_DATABASE_URL"] = url
            run("pytest", "-q", "-W", "error", "--tb=short", "-m", "postgres")
        else:
            run("apps.api")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
