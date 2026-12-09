"""enable/disable and @accelerate: Zig runs only while it is exactly what was gated."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import shutil
import zlib
from pathlib import Path

import pytest

from zig_anything import gate, integrate, manifest, recorder, runtime, verifier

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "checksum"
DATA = bytes(range(256)) * 50


def make_unit(root: Path, port: Path = EXAMPLE / "checksum.zig") -> manifest.Manifest:
    root.mkdir(parents=True, exist_ok=True)
    shutil.copy(EXAMPLE / "checksum.py", root / "checksum.py")
    shutil.copy(port, root / "checksum.zig")
    toml = (EXAMPLE / "zig-anything.toml").read_text()
    toml = toml.replace("[verification]\n", '[verification]\ntargets = ["native"]\n')
    (root / "zig-anything.toml").write_text(toml.replace("cases = 300", "cases = 60"))
    return manifest.load(root)


@pytest.fixture(scope="module")
def gated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A unit whose real port has passed the gate once; tests copy it."""
    root = tmp_path_factory.mktemp("gated")
    m = make_unit(root)
    recorder.record(m)
    assert gate.gate(m)["passed"]
    return root


@pytest.fixture
def unit(gated: Path, tmp_path: Path) -> manifest.Manifest:
    shutil.copytree(gated, tmp_path / "u")
    return manifest.load(tmp_path / "u")


def import_adler32(m: manifest.Manifest):
    spec = importlib.util.spec_from_file_location(f"_t_{id(m)}", m.source_file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.adler32


def test_enable_refused_without_a_gate(tmp_path: Path) -> None:
    m = make_unit(tmp_path)
    recorder.record(m)
    with pytest.raises(verifier.NotVerified, match="not gated"):
        integrate.enable(m)


def test_enable_refused_after_a_failed_gate(tmp_path: Path) -> None:
    m = make_unit(tmp_path, ROOT / "fixtures" / "adler32_swapped.zig")
    recorder.record(m)
    assert not gate.gate(m)["passed"]
    with pytest.raises(verifier.NotVerified, match="FAILED"):
        integrate.enable(m)


def test_enabled_port_runs_and_disable_rolls_back(unit: manifest.Manifest) -> None:
    assert import_adler32(unit).zig_anything_status == "python: not enabled"
    integrate.enable(unit)
    fn = import_adler32(unit)
    assert fn.zig_anything_status.startswith("zig: ")
    assert fn(DATA) == zlib.adler32(DATA)
    assert integrate.disable(unit)
    assert import_adler32(unit).zig_anything_status == "python: not enabled"


def test_port_edited_after_enable_falls_back_to_python(unit: manifest.Manifest) -> None:
    integrate.enable(unit)
    unit.target_file.write_text(unit.target_file.read_text() + "// edited\n")
    status = import_adler32(unit).zig_anything_status
    assert status.startswith("python: changed since enable: target_sha256")


def test_reference_edited_after_enable_falls_back_to_python(unit: manifest.Manifest) -> None:
    integrate.enable(unit)
    src = unit.source_file.read_text()
    unit.source_file.write_text(src.replace("return (b << 16) | a", "return (b << 16) | a | 1"))
    assert "reference_sha256" in import_adler32(unit).zig_anything_status


def test_comments_and_decorators_do_not_count_as_changes(unit: manifest.Manifest) -> None:
    before = integrate.reference_digest(unit)
    src = unit.source_file.read_text()
    unit.source_file.write_text(src.replace("@accelerate\n", "") + "\n# a trailing comment\n")
    assert integrate.reference_digest(unit) == before


def test_kill_switch_forces_python(unit: manifest.Manifest, monkeypatch) -> None:
    integrate.enable(unit)
    monkeypatch.setenv("ZIG_ANYTHING_DISABLE", "1")
    assert import_adler32(unit).zig_anything_status == "python: ZIG_ANYTHING_DISABLE=1"


def test_recording_always_uses_python_even_when_enabled(unit: manifest.Manifest) -> None:
    integrate.enable(unit)
    assert import_adler32(unit).zig_anything_status.startswith("zig: ")
    ref = recorder.load_reference(unit)
    assert not hasattr(ref, "zig_anything_status"), "reference must be the undecorated body"


def test_out_of_contract_arguments_are_not_passed_to_zig(unit: manifest.Manifest) -> None:
    assert runtime.in_contract(unit, (b"abc",))
    assert not runtime.in_contract(unit, ("abc",))
    assert not runtime.in_contract(unit, (bytearray(b"abc"),))
    assert not runtime.in_contract(unit, (b"a", b"b"))
    u8 = dataclasses.replace(unit, args=["u8"])
    assert runtime.in_contract(u8, (255,))
    assert not runtime.in_contract(u8, (256,)), "the C ABI would silently truncate it"
    assert not runtime.in_contract(u8, (-1,))
    assert not runtime.in_contract(u8, (True,))


def test_swapped_library_is_not_loaded(unit: manifest.Manifest) -> None:
    record = integrate.enable(unit)
    lib = integrate.enabled_dir(unit) / record["library"]
    lib.write_bytes(lib.read_bytes() + b"\0")
    assert import_adler32(unit).zig_anything_status == (
        "python: library changed since enable; enable again"
    )


def test_library_name_cannot_leave_the_enabled_folder(unit: manifest.Manifest) -> None:
    integrate.enable(unit)
    path = integrate.record_path(unit)
    record = json.loads(path.read_text())
    path.write_text(json.dumps(record | {"library": "../../evil.dylib"}))
    assert "invalid library name" in import_adler32(unit).zig_anything_status


@pytest.mark.parametrize("bad", ["../escape", "a/b", "", "UPPER", ".hidden"])
def test_manifest_id_must_be_a_plain_name(tmp_path: Path, bad: str) -> None:
    m = make_unit(tmp_path)
    m.path.write_text(m.path.read_text().replace('id = "adler32"', f'id = "{bad}"'))
    with pytest.raises(ValueError, match="migration.id"):
        manifest.load(m.path)


def test_symlinked_enabled_folder_is_refused(unit: manifest.Manifest, tmp_path: Path) -> None:
    integrate.enable(unit)
    planted = tmp_path / "planted"
    integrate.enabled_dir(unit).rename(planted)
    integrate.enabled_dir(unit).symlink_to(planted, target_is_directory=True)
    assert "symlinked" in import_adler32(unit).zig_anything_status


def test_agent_cleanup_removes_a_symlinked_enabled_folder(
    unit: manifest.Manifest, tmp_path: Path
) -> None:
    from zig_anything import agent

    planted = tmp_path / "planted"
    planted.mkdir()
    (planted / "enabled.json").write_text("{}")
    integrate.enabled_dir(unit).symlink_to(planted, target_is_directory=True)
    agent._drop_enabled(unit)
    assert not integrate.enabled_dir(unit).exists()
    assert not integrate.enabled_dir(unit).is_symlink()
    assert (planted / "enabled.json").exists(), "the link is removed, not its target"


def test_symlinked_evidence_folder_is_refused(unit: manifest.Manifest, tmp_path: Path) -> None:
    integrate.enable(unit)
    moved = tmp_path / "moved"
    (unit.root / ".zig-anything").rename(moved)
    (unit.root / ".zig-anything").symlink_to(moved, target_is_directory=True)
    assert "symlinked" in import_adler32(unit).zig_anything_status
