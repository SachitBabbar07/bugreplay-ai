import pytest
from fastapi.testclient import TestClient

from apps.shop.cart import Build
from apps.shop.server import create_shop


@pytest.fixture
def client():
    with TestClient(create_shop(Build.REFERENCE), base_url="http://127.0.0.1") as session:
        yield session


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (Build.ORIGINAL, 5_200_000),
        (Build.PARTIAL, 5_100_000),
        (Build.REFERENCE, 5_000_000),
        (Build.ALTERNATIVE, 5_000_000),
    ],
)
def test_remove_whole_line(build, expected):
    with TestClient(create_shop(build), base_url="http://127.0.0.1") as session:
        result = session.post(
            "/cart",
            json={"action": "remove", "sku": "mouse", "items": {"laptop": 1, "mouse": 2}},
        )
    assert result.json() == {"items": {"laptop": 1}, "subtotal": expected}


def test_mutations_do_not_share_cart_state(client):
    add = {"action": "add", "sku": "mouse", "items": {}}
    first = client.post("/cart", json=add).json()
    assert first == client.post("/cart", json=add).json()
    assert first["items"] == {"mouse": 1}
    two = client.post("/cart", json={**add, "items": first["items"]}).json()
    assert two["subtotal"] == 200_000
    result = client.post("/cart", json={**add, "items": two["items"], "action": "decrement"})
    assert result.json() == first
    reset = client.post("/cart", json={"items": first["items"], "action": "reset"})
    assert reset.json() == {"items": {}, "subtotal": 0}


@pytest.mark.parametrize("count", [True, 0, -1, 4, "2", 2.5])
def test_invalid_item_count_is_rejected(client, count):
    data = {"action": "remove", "sku": "mouse", "items": {"mouse": count}}
    assert client.post("/cart", json=data).status_code == 422


def test_shop_rejects_unknown_or_conflicting_inputs(client):
    data = {"action": "remove", "sku": "mouse", "items": {}}
    assert client.post("/cart", json=data).status_code == 409
    assert client.post("/cart", json={**data, "subtotal": 5}).status_code == 422
    assert client.post("/cart", json={**data, "sku": "unknown"}).status_code == 422
    assert client.post("/cart", json={**data, "action": "checkout"}).status_code == 422
    assert client.get("/", headers={"Host": "unregistered.invalid"}).status_code == 400
