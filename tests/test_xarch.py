"""The cross-architecture check must catch ports that are only right on the host."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from zig_anything import manifest, recorder, xarch

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "checksum"

ON_APPLE_SILICON = xarch.host() == ("aarch64", "macos")


def unit(tmp_path: Path, target: Path, targets: list[str], require_run: bool = False):
    shutil.copy(EXAMPLE / "checksum.py", tmp_path / "checksum.py")
    shutil.copy(target, tmp_path / "checksum.zig")
    toml = (EXAMPLE / "zig-anything.toml").read_text()
    toml = toml.replace(
        "[verification]\n",
        f"[verification]\ntargets = {targets!r}\nrequire_run = {str(require_run).lower()}\n",
    )
    (tmp_path / "zig-anything.toml").write_text(toml.replace("'", '"'))
    m = manifest.load(tmp_path)
    recorder.record(m)
    return m, recorder.read_cases(m.recorded_cases)


def by_target(results: list[xarch.TargetResult]) -> dict[str, xarch.TargetResult]:
    return {r.target: r for r in results}


def test_real_port_compiles_everywhere_and_passes_where_it_runs(tmp_path: Path) -> None:
    m, cases = unit(tmp_path, EXAMPLE / "checksum.zig", ["native", "aarch64-linux", "x86-linux"])
    results = xarch.check(m, cases)
    assert all(r.compiled for r in results), results
    assert by_target(results)["native"].passed
    passed, _ = xarch.summarize(results, require_run=False)
    assert passed


def test_64bit_assumption_fails_to_compile_for_32bit(tmp_path: Path) -> None:
    port = ROOT / "fixtures" / "adler32_64bit_only.zig"
    m, cases = unit(tmp_path, port, ["native", "x86-linux"])
    r = by_target(xarch.check(m, cases))
    assert r["native"].passed, "the bug must be invisible on the host"
    assert not r["x86-linux"].compiled
    assert "does not compile" in r["x86-linux"].detail


@pytest.mark.skipif(not ON_APPLE_SILICON, reason="runs x86_64 macOS through Rosetta")
def test_bug_that_only_shows_on_x86_64_is_caught_through_rosetta(tmp_path: Path) -> None:
    port = ROOT / "fixtures" / "adler32_x86_64_only_bug.zig"
    m, cases = unit(tmp_path, port, ["native", "x86_64-macos"])
    r = by_target(xarch.check(m, cases))
    assert r["native"].passed, "the bug must be invisible on the host"
    assert r["x86_64-macos"].ran and r["x86_64-macos"].runner == "rosetta"
    assert not r["x86_64-macos"].passed
    assert "mismatches" in r["x86_64-macos"].detail


def test_unrun_targets_fail_only_when_required() -> None:
    results = [
        xarch.TargetResult("native", compiled=True, ran=True, passed=True, runner="native"),
        xarch.TargetResult("riscv64-linux", compiled=True),
    ]
    assert xarch.summarize(results, require_run=False)[0]
    passed, detail = xarch.summarize(results, require_run=True)
    assert not passed
    assert "compiled only: riscv64-linux" in detail


def test_native_target_runs_directly(tmp_path: Path) -> None:
    cmd, runner = xarch.run_command("native", tmp_path / "bin")
    assert cmd == [str(tmp_path / "bin")] and runner == "native"
