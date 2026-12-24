"""Small stateless cart service with deliberately different removal implementations."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Sku = Literal["laptop", "mouse"]
Quantity = Annotated[int, Field(strict=True, ge=1, le=3)]


@dataclass(frozen=True)
class Product:
    name: str
    paise: int


CATALOG: dict[Sku, Product] = {
    "laptop": Product("Field Laptop", 5_000_000),
    "mouse": Product("Arc Mouse", 100_000),
}


class Build(StrEnum):
    ORIGINAL = "original"
    PARTIAL = "partial"
    REFERENCE = "reference"
    ALTERNATIVE = "alternative"


class Mutation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    items: dict[Sku, Quantity]
    action: Literal["add", "remove", "decrement", "reset"]
    sku: Sku | None = None


def merchandise(items: dict[Sku, int]) -> int:
    return sum(CATALOG[sku].paise * count for sku, count in items.items())


def change_cart(build: Build, request: Mutation) -> tuple[dict[Sku, int], int]:
    """Each request describes the browser's current lines. Prices stay server-owned."""
    items = request.items.copy()
    action, sku = request.action, request.sku
    if action == "reset" and sku is None:
        return {}, 0
    if sku is None or action == "reset":
        raise ValueError("Invalid product for this operation.")
    if action == "add":
        if items.get(sku, 0) == 3:
            raise ValueError("Limit of three units per line.")
        items[sku] = items.get(sku, 0) + 1
    elif sku not in items:
        raise ValueError("This item is no longer in the cart.")
    elif action == "decrement":
        if items[sku] == 1:
            raise ValueError("Use Remove for the last unit.")
        items[sku] -= 1
    else:
        previous = merchandise(items)
        removed = items.pop(sku)
        unit_price = CATALOG[sku].paise
        match build:
            case Build.ORIGINAL:
                return items, previous  # Deliberate defect: stale display.
            case Build.PARTIAL:
                return items, previous - unit_price  # Ignores quantity.
            case Build.ALTERNATIVE:
                return items, previous - unit_price * removed
            case Build.REFERENCE:
                return items, merchandise(items)
    return items, merchandise(items)
