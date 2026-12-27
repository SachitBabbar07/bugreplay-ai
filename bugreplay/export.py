"""Build a reproducible pytest bundle from one explicitly approved cart plan."""

import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from .plan import CartPlan, parse_plan

ENGINE = Path(__file__).resolve().parent
TEMPLATE = ENGINE / "templates" / "cart_v1"
TEMPLATE_FILES = ("README.md", "conftest.py", "pytest.ini", "requirements.txt", "test_removal.py")
HELPERS = ("cart_ui.py", "plan.py", "traffic.py", "verification.py")
FIXTURE_FILES = (
    "apps/__init__.py",
    "apps/shop/__init__.py",
    "apps/shop/cart.py",
    "apps/shop/server.py",
    "apps/shop/static/index.html",
    "apps/shop/static/shop.css",
    "apps/shop/static/shop.js",
)
TEST_ID = "test_removal.py::test_retained_sum"


def _json(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def compile_bundle(plan: CartPlan, *, approved_digest: str) -> bytes:
    """Only the data fixture varies with the plan. All source paths are fixed here."""
    plan = CartPlan.model_validate(plan)
    if plan.digest != approved_digest:
        raise ValueError("Approval must match the exact cart plan SHA-256.")
    fixture = _json(plan.model_dump(mode="json"))
    if parse_plan(fixture) != plan:
        raise ValueError("Invalid cart fixture.")

    files = {name: (TEMPLATE / name).read_bytes() for name in TEMPLATE_FILES}
    files.update({"cart_case/" + name: (ENGINE / name).read_bytes() for name in HELPERS})
    files.update({name: (ENGINE.parent / name).read_bytes() for name in FIXTURE_FILES})
    files["cart_case/__init__.py"] = b""
    files["case.json"] = fixture
    files["manifest.json"] = _json(
        {
            "schema_version": 1,
            "template": "cart_v1",
            "python": "3.12",
            "plan_sha256": plan.digest,
            "test_id": TEST_ID,
            "assertion_id": plan.rule,
            "files": {name: sha256(data).hexdigest() for name, data in files.items()},
        }
    )

    # Identical file order, metadata and stored bytes across machines and times.
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(files.items()):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    return output.getvalue()
