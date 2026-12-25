"""Closed, versioned action vocabulary for the synthetic cart policy."""

import hashlib
import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

MAX_PLAN_BYTES = 8192
MAX_STEPS = 20
Quantity = Annotated[int, Field(ge=1, le=3)]
StepNumber = Annotated[int, Field(ge=1, le=MAX_STEPS)]


class Contract(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, revalidate_instances="always"
    )


class OpenShop(Contract):
    op: Literal["open_shop"] = "open_shop"


class Add(Contract):
    op: Literal["add"] = "add"
    sku: Literal["laptop", "mouse"]


class Increase(Contract):
    op: Literal["increase"] = "increase"
    sku: Literal["mouse"]


class ReadCart(Contract):
    op: Literal["read_cart"] = "read_cart"


class RemoveLine(Contract):
    op: Literal["remove_line"] = "remove_line"
    sku: Literal["mouse"]


class VerifyRemoval(Contract):
    op: Literal["verify_removal"] = "verify_removal"
    before_step: StepNumber
    after_step: StepNumber


# Each operation has a separate schema. No action carries selectors, scripts or destinations.
Action = Annotated[
    OpenShop | Add | Increase | ReadCart | RemoveLine | VerifyRemoval,
    Field(discriminator="op"),
]


class CartPlan(Contract):
    rule: Literal["cart.remove_line.retained_sum.v1"]
    quantity: Quantity
    steps: tuple[Action, ...] = Field(min_length=7, max_length=MAX_STEPS)

    @model_validator(mode="after")
    def validate_flow(self) -> Self:
        opening, *setup, before, trigger, after, check = self.steps
        if not isinstance(opening, OpenShop):
            raise ValueError("Open the shop first.")
        counts: dict[str, int] = {}
        for number, step in enumerate(setup, 2):
            if isinstance(step, Add) and step.sku not in counts:
                counts[step.sku] = 1
            elif isinstance(step, Increase) and 0 < counts.get(step.sku, 0) < 3:
                counts[step.sku] += 1
            else:
                raise ValueError(f"Invalid cart transition at step {number}.")
        if counts != {"laptop": 1, "mouse": self.quantity}:
            raise ValueError("Setup must match the requested line quantities.")
        if not (
            isinstance(before, ReadCart)
            and isinstance(trigger, RemoveLine)
            and isinstance(after, ReadCart)
            and isinstance(check, VerifyRemoval)
        ):
            raise ValueError("Read the cart on both sides of removal, then verify.")
        if (check.before_step, check.after_step) != (len(self.steps) - 3, len(self.steps) - 1):
            raise ValueError("Verification must reference the two ordered cart observations.")
        return self

    @property
    def digest(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), separators=(",", ":"), sort_keys=True)
        return hashlib.sha256(canonical.encode()).hexdigest()


def removal_plan(quantity: int) -> CartPlan:
    if type(quantity) is not int or quantity not in (1, 2, 3):
        raise ValueError("Use a whole quantity from 1 to 3.")
    steps: list[Action] = [OpenShop(), Add(sku="laptop"), Add(sku="mouse")]
    steps.extend(Increase(sku="mouse") for _ in range(quantity - 1))
    steps.extend([ReadCart(), RemoveLine(sku="mouse"), ReadCart()])
    steps.append(VerifyRemoval(before_step=len(steps) - 2, after_step=len(steps)))
    return CartPlan(rule="cart.remove_line.retained_sum.v1", quantity=quantity, steps=tuple(steps))


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate plan field.")
        result[key] = value
    return result


def parse_plan(payload: bytes) -> CartPlan:
    """Validate untrusted UTF-8 JSON without echoing arbitrary input in diagnostics."""
    if not 0 < len(payload) <= MAX_PLAN_BYTES:
        raise ValueError(f"Expected between 1 and {MAX_PLAN_BYTES} bytes.")
    try:
        data = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("Malformed plan JSON or duplicate field.") from None
    if isinstance(data, dict) and isinstance(data.get("steps"), list):
        data["steps"] = tuple(data["steps"])
    try:
        return CartPlan.model_validate(data)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        location = first["loc"]
        if not location and first["type"] == "value_error":
            raise ValueError(first["msg"]) from None
        if len(location) >= 2 and location[0] == "steps" and isinstance(location[1], int):
            raise ValueError(
                f"Unsupported or malformed action at step {location[1] + 1}."
            ) from None
        raise ValueError("Check the rule, quantity, allowed fields and step count.") from None
