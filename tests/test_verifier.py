"""The verifier must pass a correct port and catch deliberately broken ones."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from zig_anything import bench, manifest, verifier

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "checksum"


def unit_with_target(tmp_path: Path, target: Path, *, strict: bool = True) -> manifest.Manifest:
    """Copy the checksum example into tmp_path, swapping in another Zig target."""
    shutil.copy(EXAMPLE / "checksum.py", tmp_path / "checksum.py")
    toml = (EXAMPLE / "zig-anything.toml").read_text()
    if not strict:
        toml = toml.replace("require_zero_mismatches = true", "require_zero_mismatches = false")
    (tmp_path / "zig-anything.toml").write_text(toml)
    shutil.copy(target, tmp_path / "checksum.zig")
    return manifest.load(tmp_path)


def test_correct_port_passes(tmp_path: Path) -> None:
    report = verifier.verify(unit_with_target(tmp_path, EXAMPLE / "checksum.zig"))
    assert report["passed"]
    assert all(m["mismatches"] == 0 for m in report["modes"])


def test_swapped_halves_mismatch_in_every_mode(tmp_path: Path) -> None:
    m = unit_with_target(tmp_path, ROOT / "fixtures" / "adler32_swapped.zig")
    report = verifier.verify(m)
    assert not report["passed"]
    assert all(mode["mismatches"] > 0 and not mode["crashed"] for mode in report["modes"])
    assert (m.evidence_dir / "verification" / "counterexamples.jsonl").read_text()


def test_overflow_traps_in_safe_and_wraps_in_fast(tmp_path: Path) -> None:
    report = verifier.verify(unit_with_target(tmp_path, ROOT / "fixtures" / "adler32_overflow.zig"))
    by_mode = {mode["mode"]: mode for mode in report["modes"]}
    assert not report["passed"]
    assert by_mode["ReleaseSafe"]["crashed"], "safety check should trap on u32 overflow"
    assert by_mode["ReleaseFast"]["mismatches"] > 0 and not by_mode["ReleaseFast"]["crashed"]


def test_mismatches_allowed_when_not_required(tmp_path: Path) -> None:
    report = verifier.verify(
        unit_with_target(tmp_path, ROOT / "fixtures" / "adler32_swapped.zig", strict=False)
    )
    assert report["passed"]
    assert not report["levels"]["V2_recorded_replay"], "V2 must still report the mismatches"


def test_crash_fails_even_when_mismatches_allowed(tmp_path: Path) -> None:
    report = verifier.verify(
        unit_with_target(tmp_path, ROOT / "fixtures" / "adler32_overflow.zig", strict=False)
    )
    assert not report["passed"]


def test_bench_refuses_unverified_and_failed(tmp_path: Path) -> None:
    m = unit_with_target(tmp_path, ROOT / "fixtures" / "adler32_swapped.zig")
    with pytest.raises(verifier.NotVerified, match="not verified"):
        bench.bench(m)
    verifier.verify(m)
    with pytest.raises(verifier.NotVerified, match="FAILED"):
        bench.bench(m)


def test_bench_runs_after_pass_and_refuses_once_port_changes(tmp_path: Path) -> None:
    m = unit_with_target(tmp_path, EXAMPLE / "checksum.zig")
    verifier.verify(m)
    assert "zig-ReleaseSafe" in bench.bench(m, repeats=1)["results"]
    with m.target_file.open("a") as f:
        f.write("\n// edited after verification\n")
    with pytest.raises(verifier.NotVerified, match="changed"):
        bench.bench(m)


@pytest.mark.parametrize("data", [b"", b"\x00\xff", b"Wikipedia", b"\xff" * 20_000])
def test_reference_matches_binascii(data: bytes) -> None:
    """The hexlify oracle is CPython's binascii, not a function written here."""
    import binascii

    from zig_anything import recorder

    ref = recorder.load_reference(manifest.load(ROOT / "examples" / "hexlify"))
    assert ref(data) == binascii.hexlify(data)


@pytest.mark.parametrize("data", [b"", b"Wikipedia", b"\xff" * 20_000])
def test_reference_matches_zlib(data: bytes) -> None:
    """Sanity check on the reference itself: the oracle must be right too."""
    import zlib

    from zig_anything import recorder

    ref = recorder.load_reference(manifest.load(EXAMPLE))
    assert ref(data) == zlib.adler32(data)
