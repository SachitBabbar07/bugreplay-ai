"""Verify the exact newly emitted bundle in clean pytest processes."""

import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from zipfile import ZipFile

from apps.shop.cart import Build

from .artifacts import write_checkpoint
from .export import TEST_ID, compile_bundle
from .plan import CartPlan
from .planning.intent import Review

ARCHIVE_NAME = "cart-regression.zip"
RESULT_LIMIT = 1024


@dataclass(frozen=True)
class Result:
    outcome: str
    expected_paise: int | None = None
    observed_paise: int | None = None


def _interpret(plan: CartPlan, returncode: int, payload: bytes) -> Result:
    """A red pytest run alone cannot establish a failed business assertion."""
    error = Result("execution_error")
    if len(payload) > RESULT_LIMIT:
        return error
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError):
        return error
    if not isinstance(data, dict) or (
        data.get("test_id") != TEST_ID
        or data.get("plan_sha256") != plan.digest
        or data.get("assertion_id") != plan.rule
    ):
        return error
    expected = data.get("expected_paise")
    observed = data.get("observed_paise")
    if type(expected) is not int or type(observed) is not int or expected <= 0 or observed < 0:
        return error
    outcome = data.get("outcome")
    if (returncode, outcome, observed == expected) not in (
        (0, "passed", True),
        (1, "assertion_failed", False),
    ):
        return error
    return Result(outcome, expected, observed)


def _invoke(folder: Path, build: Build, plan: CartPlan) -> Result:
    # Keep OS and Playwright location settings. Omit user plugins and project credentials.
    keys = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "LOCALAPPDATA",
        "APPDATA",
        "USERPROFILE",
        "PLAYWRIGHT_BROWSERS_PATH",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    try:
        run = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "pytest",
                "-q",
                "-W",
                "error",
                "--tb=no",
                "-c",
                "pytest.ini",
                "--confcutdir=.",
                "--record-cart-result",
                "--shop-build",
                build.value,
                TEST_ID,
            ],
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=75,
        )
        with (folder / "result.json").open("rb") as stream:
            return _interpret(plan, run.returncode, stream.read(RESULT_LIMIT + 1))
    except subprocess.TimeoutExpired:
        return Result("timeout")
    except OSError:
        return Result("execution_error")


def _cleanup(workspace: TemporaryDirectory) -> None:
    # On Windows the process can exit just before its working directory is released.
    for delay in (0.05, 0.1, 0.2, 0.4, 0.8):
        try:
            workspace.cleanup()
            return
        except PermissionError:
            sleep(delay)
    workspace.cleanup()


def _replay(archive: ZipFile, build: Build, plan: CartPlan) -> Result:
    workspace = TemporaryDirectory(prefix="cart-replay-")
    try:
        # Only the in-memory archive produced by compile_bundle reaches this point.
        archive.extractall(workspace.name)
        return _invoke(Path(workspace.name), build, plan)
    finally:
        _cleanup(workspace)


def _validated(results: dict[Build, Result], quantity: int) -> bool:
    expected = {
        Build.ORIGINAL: "assertion_failed",
        Build.PARTIAL: "passed" if quantity == 1 else "assertion_failed",
        Build.REFERENCE: "passed",
        Build.ALTERNATIVE: "passed",
    }
    return {build: result.outcome for build, result in results.items()} == expected and len(
        {result.expected_paise for result in results.values()}
    ) == 1


def export_case(
    folder: Path, plan: CartPlan, *, approved_digest: str, review: Review | None = None
) -> bool:
    if review and (
        review.proposal.plan != plan
        or review.proposal.plan_sha256 != approved_digest
        or review.proposal.builds != tuple(build.value for build in Build)
    ):
        raise ValueError("The review does not match this plan or build set.")
    bundle = compile_bundle(plan, approved_digest=approved_digest)
    folder.mkdir(parents=True, exist_ok=False)
    destination = folder / ARCHIVE_NAME
    destination.write_bytes(bundle)
    if destination.read_bytes() != bundle:
        raise OSError("The saved archive differs from the compiled bytes.")
    print(f"Archive: {destination.resolve()}", flush=True)
    results = {}
    with ZipFile(BytesIO(bundle)) as archive:
        test = archive.read("test_removal.py")
        preview = folder / "test_removal.py"
        preview.write_bytes(test)
        record = {
            "schema_version": 1,
            "status": "unvalidated",
            "archive_sha256": sha256(bundle).hexdigest(),
            "archive_bytes": len(bundle),
            "test_sha256": sha256(test).hexdigest(),
            "plan_sha256": plan.digest,
            "assertion_id": plan.rule,
            "test_id": TEST_ID,
            "builds": {},
        }
        if review:
            record["approval"] = {
                "draft_id": review.draft_id,
                "revision": review.revision,
                "mode": review.proposal.mode,
                "approval_sha256": review.approval_sha256,
                "builds": review.proposal.builds,
            }
        path = folder / "validation.json"
        write_checkpoint(path, json.dumps(record, indent=2))
        for build in Build:
            start = monotonic()
            try:
                result = _replay(archive, build, plan)
            except OSError:
                result = Result("workspace_error")
            results[build] = result
            record["builds"][build.value] = {
                **asdict(result),
                "elapsed_ms": round(1000 * (monotonic() - start)),
            }
            amounts = ""
            if result.expected_paise is not None:
                amounts = f"expected={result.expected_paise} observed={result.observed_paise} paise"
            print(f"{build.value:12} {result.outcome:18} {amounts}", flush=True)
            write_checkpoint(path, json.dumps(record, indent=2))
    if (
        not _validated(results, plan.quantity)
        or destination.read_bytes() != bundle
        or preview.read_bytes() != test
    ):
        return False
    record["status"] = "validated"
    write_checkpoint(path, json.dumps(record, indent=2))
    return True
