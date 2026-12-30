"""The demo refuses non-local settings and rejected inputs before opening a transaction."""

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from apps.api.server import MAX_REQUEST_BYTES, ORIGIN, create_api
from bugreplay.storage import connect_lab


@pytest.mark.parametrize(
    "dsn",
    [
        "sqlite:///private",
        "postgresql+psycopg://user:private@outside.invalid/lab",
        "postgresql+psycopg://user:private@127.0.0.1/lab?host=outside.invalid",
        "postgresql+psycopg://user:private@127.0.0.1:invalid/lab",
        "postgresql+psycopg://user@127.0.0.1/lab",
    ],
)
def test_database_configuration_denies_external_or_ambiguous_destinations(dsn):
    with pytest.raises(ValueError) as failure:
        connect_lab(dsn)
    assert "private" not in str(failure.value)


@pytest.mark.parametrize(
    ("headers", "body", "status"),
    [
        ({}, b"", 403),
        ({"Origin": "null"}, b"", 403),
        ({"Origin": "http://127.0.0.1:8031"}, b"", 403),
        ({"Origin": ORIGIN, "Host": "other.invalid"}, b"", 403),
        ({"Origin": ORIGIN, "Content-Type": "text/plain"}, b"private", 415),
        (
            {"Origin": ORIGIN, "Content-Type": "application/json"},
            b"!" * (MAX_REQUEST_BYTES + 1),
            413,
        ),
        ({"Origin": ORIGIN, "Transfer-Encoding": "chunked"}, b"", 411),
    ],
)
def test_untrusted_requests_stop_before_session_creation(headers, body, status):
    engine = Mock()
    with TestClient(create_api(engine), base_url=ORIGIN) as session:
        response = session.post("/api/v1/sessions/demo", headers=headers, content=body)
        assert response.status_code == status
        assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
        assert "private" not in response.text and "set-cookie" not in response.headers
        engine.begin.assert_not_called()
