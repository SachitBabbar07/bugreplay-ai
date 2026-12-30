"""Database connections shared by migrations, API requests and local workers."""

import os

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def connect_lab(dsn: str | None = None) -> Engine:
    try:
        url = make_url(dsn or os.environ.get("BUGREPLAY_DATABASE_URL", ""))
        if (
            url.drivername == "postgresql+psycopg"
            and url.host == "127.0.0.1"
            and url.database
            and url.username
            and url.password
            and not url.query
        ):
            return create_engine(
                url,
                hide_parameters=True,
                pool_pre_ping=True,
                connect_args={"connect_timeout": 5, "options": "-c timezone=UTC"},
            )
    except (ArgumentError, ValueError):
        pass
    raise ValueError("Configure a loopback BUGREPLAY_DATABASE_URL as described in docs/API.md.")
