import json
import subprocess
import sys
import tomllib
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from pydantic import ValidationError

from apps.shop.cart import Build
from bugreplay import replay
from bugreplay.__main__ import main
from bugreplay.export import TEST_ID, compile_bundle
from bugreplay.plan import parse_plan, removal_plan


def _bundle(plan):
    return compile_bundle(plan, approved_digest=plan.digest)


def test_export_preview_and_wrong_approval_never_run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    run = Mock()
    monkeypatch.setattr(replay, "_replay", run)
    argv = ["bugreplay", "export", "--quantity", "2"]
    monkeypatch.setattr(sys, "argv", argv)
    main()
    preview = capsys.readouterr().out
    assert removal_plan(2).digest in preview and '"op": "remove_line"' in preview
    monkeypatch.setattr(sys, "argv", [*argv, "--approve", removal_plan(1).digest])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    run.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_export_revalidates_forged_operation_and_binds_approval_to_order():
    plan = removal_plan(2)
    broken = plan.steps[1].model_copy(update={"sku": 'mouse"); unexpected() #'})
    forged = plan.model_copy(update={"steps": (plan.steps[0], broken, *plan.steps[2:])})
    with pytest.raises(ValidationError):
        compile_bundle(forged, approved_digest=plan.digest)
    payload = plan.model_dump(mode="json")
    payload["steps"][1:3] = reversed(payload["steps"][1:3])
    reordered = parse_plan(json.dumps(payload).encode())
    with pytest.raises(ValueError, match="Approval"):
        compile_bundle(reordered, approved_digest=plan.digest)
    with ZipFile(BytesIO(_bundle(reordered))) as archive:
        assert parse_plan(archive.read("case.json")) == reordered


def test_archive_is_deterministic_and_only_data_and_manifest_vary():
    cases = [removal_plan(i) for i in (1, 2, 3)]
    static = []
    for plan in cases:
        first = _bundle(plan)
        assert first == _bundle(plan)
        with ZipFile(BytesIO(first)) as archive:
            assert archive.testzip() is None
            files = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(files.pop("manifest.json"))
        assert manifest["files"] == {k: sha256(v).hexdigest() for k, v in files.items()}
        assert manifest["plan_sha256"] == plan.digest
        assert manifest["test_id"] == TEST_ID
        assert manifest["assertion_id"] == plan.rule
        assert parse_plan(files.pop("case.json")) == plan
        assert set(files) == {
            "README.md",
            "conftest.py",
            "pytest.ini",
            "requirements.txt",
            "test_removal.py",
            "cart_case/__init__.py",
            "cart_case/plan.py",
            "cart_case/traffic.py",
            "cart_case/cart_ui.py",
            "cart_case/verification.py",
            "apps/__init__.py",
            "apps/shop/__init__.py",
            "apps/shop/cart.py",
            "apps/shop/server.py",
            "apps/shop/static/index.html",
            "apps/shop/static/shop.css",
            "apps/shop/static/shop.js",
        }
        source = files["test_removal.py"].decode()
        assert "from bugreplay" not in source
        assert not any(build.value in source for build in Build)
        assert "5000000" not in source and "5_000_000" not in source
        static.append(files)
    assert static[0] == static[1] == static[2]


def test_pinned_export_requirements_match_lock():
    lock = tomllib.loads((Path(__file__).parents[1] / "uv.lock").read_text(encoding="utf-8"))
    versions = {p["name"]: p["version"] for p in lock["package"]}
    with ZipFile(BytesIO(_bundle(removal_plan(1)))) as archive:
        requirements = archive.read("requirements.txt").decode().splitlines()
    for requirement in requirements:
        name, version = requirement.split(" ;")[0].split("==")
        assert version == versions[name]


@pytest.mark.parametrize(
    ("exit_code", "changes"),
    [
        (0, {}),
        (2, {}),
        (1, {"test_id": "test_other"}),
        (1, {"plan_sha256": "stale"}),
        (1, {"assertion_id": "setup"}),
        (1, {"outcome": "execution_error"}),
        (1, {"expected_paise": True}),
        (1, {"observed_paise": 500}),
        (0, {"outcome": "passed"}),
        (1, {"observed_paise": None}),
    ],
)
def test_exit_code_or_wrong_assertion_cannot_validate(exit_code, changes):
    plan = removal_plan(2)
    data = {
        "outcome": "assertion_failed",
        "plan_sha256": plan.digest,
        "test_id": TEST_ID,
        "assertion_id": plan.rule,
        "expected_paise": 500,
        "observed_paise": 700,
        **changes,
    }
    result = replay._interpret(plan, exit_code, json.dumps(data).encode())
    assert result == replay.Result("execution_error")


@pytest.mark.parametrize("payload", [b"", b"[1]", b"{", b" " * 1025, b"\xff"])
def test_missing_invalid_or_oversized_results_fail_closed(payload):
    assert replay._interpret(removal_plan(2), 1, payload).outcome == "execution_error"


def test_transient_windows_cleanup_lock_is_retried(monkeypatch):
    workspace = Mock()
    workspace.cleanup.side_effect = [PermissionError, None]
    monkeypatch.setattr(replay, "sleep", Mock())
    replay._cleanup(workspace)
    assert workspace.cleanup.call_count == 2


def test_timeout_keeps_export_unvalidated_without_driver_details(tmp_path, monkeypatch):
    monkeypatch.setattr(
        subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("private", 75))
    )
    plan = removal_plan(2)
    folder = tmp_path / "output"
    assert not replay.export_case(folder, plan, approved_digest=plan.digest)
    report = (folder / "validation.json").read_text(encoding="utf-8")
    assert "private" not in report
    assert json.loads(report)["status"] == "unvalidated"
    assert all(row["outcome"] == "timeout" for row in json.loads(report)["builds"].values())


@pytest.mark.parametrize("changed", ["test_removal.py", replay.ARCHIVE_NAME])
def test_change_to_either_saved_copy_prevents_validation(tmp_path, monkeypatch, changed):
    folder = tmp_path / "export"
    plan = removal_plan(2)

    def simulated_replay(archive, build, case):
        if build == Build.ORIGINAL:
            with (folder / changed).open("ab") as stream:
                stream.write(b"changed")
        if build in (Build.ORIGINAL, Build.PARTIAL):
            return replay.Result("assertion_failed", 500, 700)
        return replay.Result("passed", 500, 500)

    monkeypatch.setattr(replay, "_replay", simulated_replay)
    assert not replay.export_case(folder, plan, approved_digest=plan.digest)
    report = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert report["status"] == "unvalidated" and len(report["builds"]) == 4
    assert not list(folder.glob("*.tmp"))


@pytest.mark.browser
@pytest.mark.parametrize("quantity", [1, 2])
def test_clean_pytest_matrix_matches_cart_observations(tmp_path, monkeypatch, quantity):
    # The child must ignore user pytest flags and run outside the repository.
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    folder = tmp_path / "export"
    plan = removal_plan(quantity)
    assert replay.export_case(folder, plan, approved_digest=plan.digest)
    record = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    assert record["status"] == "validated"
    archive = (folder / replay.ARCHIVE_NAME).read_bytes()
    assert archive == _bundle(plan)
    assert record["archive_sha256"] == sha256(archive).hexdigest()
    with ZipFile(BytesIO(archive)) as bundle:
        test = bundle.read("test_removal.py")
    assert (folder / "test_removal.py").read_bytes() == test
    assert record["test_sha256"] == sha256(test).hexdigest()
    assert record["plan_sha256"] == plan.digest
    assert record["assertion_id"] == plan.rule
    observations = {
        "original": 5_000_000 + 100_000 * quantity,
        "partial": 5_000_000 + 100_000 * (quantity - 1),
        "reference": 5_000_000,
        "alternative": 5_000_000,
    }
    assert record["builds"].keys() == observations.keys()
    for build, observed in observations.items():
        row = record["builds"][build]
        assert row["expected_paise"] == 5_000_000 and row["observed_paise"] == observed
        assert row["outcome"] == ("passed" if observed == 5_000_000 else "assertion_failed")


@pytest.mark.browser
def test_unrelated_setup_assertion_is_never_credited(tmp_path):
    plan = removal_plan(2)
    with ZipFile(BytesIO(_bundle(plan))) as archive:
        archive.extractall(tmp_path)
    script = tmp_path / "apps/shop/static/shop.js"
    source = script.read_text(encoding="utf-8")
    # Damage the starting total only. The ordinary pytest exit code is still 1.
    target = "render(snapshot.subtotal);"
    assert target in source
    script.write_text(source.replace(target, "render(snapshot.subtotal + 100);"), encoding="utf-8")
    assert replay._invoke(tmp_path, Build.ORIGINAL, plan) == replay.Result("execution_error")
