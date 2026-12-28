"""Reviewed policies and fixed clarification choices for the local shop."""

from typing import Literal

from ..plan import Contract

FieldName = Literal["surface", "action", "item", "quantity", "amount", "effect", "outcome"]


class Policy(Contract):
    rule: str
    surface: str
    action: str
    item: str
    quantities: tuple[int, ...]
    default_quantity: int
    assumptions: tuple[str, ...]
    preconditions: str
    trigger: str
    expected: str
    symptom: str

    def accepts(self, field: FieldName, value: str) -> bool:
        allowed = {
            "surface": (self.surface,),
            "action": (self.action,),
            "item": (self.item,),
            "quantity": tuple(map(str, self.quantities)),
            "amount": ("subtotal",),
            "effect": ("removed", "require_removal"),
            "outcome": ("unchanged", "verify_sum"),
        }
        return value in allowed[field]


CART_REMOVAL = Policy(
    rule="cart.remove_line.retained_sum.v1",
    surface="cart",
    action="remove_line",
    item="mouse",
    quantities=(1, 2, 3),
    default_quantity=1,
    assumptions=(
        "The local shop uses one Field Laptop and one Arc Mouse line.",
        "An unspecified product is represented by the mouse. Its default quantity is one.",
        "The merchandise subtotal is in INR with no fees, discounts or taxes.",
    ),
    preconditions="The two lines, quantities, positive prices and starting subtotal must agree.",
    trigger="Remove the entire mouse line. The laptop must remain unchanged.",
    expected="The subtotal must equal the remaining unit prices times their quantities.",
    symptom="The displayed subtotal stays unchanged even though the mouse line disappeared.",
)
POLICIES = (CART_REMOVAL,)


class Clarification(Contract):
    status: Literal["needs_clarification"] = "needs_clarification"
    field: FieldName
    question: str
    choices: tuple[str, ...]


SURFACE = Clarification(
    field="surface",
    question="Where did you see the problem?",
    choices=("cart", "checkout", "other"),
)
ACTION = Clarification(
    field="action",
    question="Did you remove the entire line, decrease its quantity or do something else?",
    choices=("remove_line", "decrease", "other"),
)
ITEM = Clarification(
    field="item",
    question="Which product line did you remove?",
    choices=("mouse", "laptop", "other"),
)
QUANTITY = Clarification(
    field="quantity",
    question="How many mice were on the line just before removal?",
    choices=("1", "2", "3", "other"),
)
AMOUNT = Clarification(
    field="amount",
    question="Which amount did you check after removal?",
    choices=("subtotal", "order_total", "other"),
)
EFFECT = Clarification(
    field="effect",
    question="Did the mouse disappear from the cart or was it still listed?",
    choices=("removed", "still_listed"),
)
OUTCOME = Clarification(
    field="outcome",
    question="Did the subtotal stay unchanged or do you want to check the remaining sum?",
    choices=("unchanged", "verify_sum", "other"),
)
EXPECTATION = Clarification(
    field="outcome",
    question="Should the subtotal equal the remaining merchandise after the line disappears?",
    choices=("verify_sum", "other"),
)
