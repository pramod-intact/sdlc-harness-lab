"""Foundation validation tests for sdlc-harness-lab."""

from __future__ import annotations

from pathlib import Path

import pytest

from controller.cli import main as cli_main
from controller.config import HARNESS_IDS, load_yaml, validate_all
from controller.packager import compute_pack_digest, package_harness

REPO_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_DIRS = [
    "specifications",
    "scenarios",
    "shared",
    "agents",
    "harnesses/A",
    "harnesses/B",
    "harnesses/C",
    "harnesses/D",
    "policies",
    "controller",
    "scripts",
    "tests",
    "docs",
]

# Terms that must never leak into stack-independent harness layers.
APP_SPECIFIC_TOKENS = (
    "weatherflow",
    "open-meteo",
    "dotnet",
    "asp.net",
    "entityframework",
    "sqlite",
    "react",
    "vite",
    "xunit",
    "vitest",
    "playwright",
)


def test_required_directories_exist() -> None:
    for rel in REQUIRED_DIRS:
        assert (REPO_ROOT / rel).is_dir(), f"Missing required directory: {rel}"


def test_validate_all_manifests() -> None:
    result = validate_all(REPO_ROOT)
    assert tuple(sorted(result["harnesses"].keys())) == HARNESS_IDS
    assert "weatherflow" in result["packs"]


def test_reusable_harnesses_are_stack_independent() -> None:
    reusable_dirs = ("harnesses", "agents", "shared", "policies", "controller")
    for top in reusable_dirs:
        for path in (REPO_ROOT / top).rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            content = path.read_text(encoding="utf-8").lower()
            for token in APP_SPECIFIC_TOKENS:
                assert token not in content, (
                    f"Application/stack token '{token}' leaked into reusable file: "
                    f"{path.relative_to(REPO_ROOT)}"
                )


def test_weatherflow_scenarios_use_frozen_snapshots_for_2_and_3() -> None:
    manifest = load_yaml(REPO_ROOT / "scenarios" / "weatherflow" / "manifest.yaml")
    by_id = {entry["id"]: entry for entry in manifest["scenarios"]}
    assert set(by_id.keys()) == {"01-greenfield", "02-change", "03-defect"}

    for sid in ("02-change", "03-defect"):
        scen = load_yaml(REPO_ROOT / by_id[sid]["file"])
        assert scen["baseline"]["source"] == "frozen-reference-snapshot"
        assert scen["baseline"]["uses_scenario_1_output"] is False
        assert scen["baseline"]["snapshot_ref"]


def test_weatherflow_pack_is_byte_identical_across_harnesses_a_to_d(tmp_path: Path) -> None:
    expected_sha, expected_files = compute_pack_digest(REPO_ROOT, "weatherflow")
    digests: dict[str, str] = {}

    for hid in HARNESS_IDS:
        out_dir = tmp_path / f"deploy-{hid}"
        manifest = package_harness(REPO_ROOT, hid, "weatherflow", out_dir)
        digests[hid] = manifest["pack_sha256"]
        assert manifest["pack_files"] == expected_files
        assert (out_dir / "harness" / "harnesses" / hid / "harness.yaml").is_file()
        pack_yaml = out_dir / "application-pack" / "specifications" / "weatherflow" / "pack.yaml"
        assert pack_yaml.is_file()

    assert set(digests.values()) == {expected_sha}


def test_cli_validate_and_verify_pack(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["validate", "--repo-root", str(REPO_ROOT)]) == 0
    assert cli_main(["verify-pack", "--pack", "weatherflow", "--repo-root", str(REPO_ROOT)]) == 0
    captured = capsys.readouterr()
    assert "weatherflow" in captured.out
