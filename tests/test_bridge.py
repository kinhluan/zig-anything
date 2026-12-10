from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from zig_anything import bridge, manifest, toolchain

SRC = """
def scale(data: bytes, factor: int) -> int:
    return len(data) * factor

def untyped(x):
    return x

def texty(s: str) -> int:
    return len(s)
"""


@pytest.fixture
def py_file(tmp_path: Path) -> Path:
    p = tmp_path / "mod.py"
    p.write_text(SRC)
    return p


def test_hints_become_manifest_and_stub(py_file: Path) -> None:
    m_path, z_path, warnings = bridge.bridge(py_file, "scale")
    m = manifest.load(m_path)
    assert (m.args, m.returns, m.source_symbol) == (["bytes", "i64"], "i64", "scale")
    assert m.source_file == py_file
    stub = z_path.read_text()
    assert "export fn scale(data_ptr: [*]const u8, data_len: usize, factor: i64) i64 {" in stub
    assert bridge.STUB_MARKER in stub
    assert warnings, "an unbounded Python int mapped to i64 must be flagged"


def test_overrides_replace_guessed_widths(py_file: Path) -> None:
    m_path, _, warnings = bridge.bridge(py_file, "scale", args=["bytes", "u16"], returns="u32")
    m = manifest.load(m_path)
    assert (m.args, m.returns) == (["bytes", "u16"], "u32")
    assert warnings == []


@pytest.mark.parametrize(
    "symbol, message",
    [
        ("untyped", "no type hint"),
        ("texty", "not supported"),
        ("missing", "no top-level function"),
    ],
)
def test_unsupported_functions_are_refused(py_file: Path, symbol: str, message: str) -> None:
    with pytest.raises(bridge.BridgeError, match=message):
        bridge.bridge(py_file, symbol)


def test_bytes_return_becomes_owned_out_parameters(tmp_path: Path) -> None:
    src = tmp_path / "hex.py"
    src.write_text("def hexlify(data: bytes) -> bytes:\n    return data\n")
    m_path, z_path, warnings = bridge.bridge(src, "hexlify")
    m = manifest.load(m_path)
    assert (m.args, m.returns) == (["bytes"], "bytes")
    assert warnings == []
    stub = z_path.read_text()
    assert (
        "export fn hexlify(data_ptr: [*]const u8, data_len: usize, "
        "out_ptr: *[*]u8, out_len: *usize) void {"
    ) in stub
    proc = subprocess.run(
        [*toolchain.zig_cmd(), "fmt", "--check", str(z_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_existing_files_are_not_overwritten(py_file: Path) -> None:
    bridge.bridge(py_file, "scale")
    with pytest.raises(bridge.BridgeError, match="exists"):
        bridge.bridge(py_file, "scale")
    bridge.bridge(py_file, "scale", force=True)
