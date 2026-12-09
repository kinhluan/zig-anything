"""The agent loop: retries with feedback, stops on PASS, reverts tampering."""

from __future__ import annotations

import shlex
import shutil
import sys
from pathlib import Path

from conftest import native_only

from zig_anything import agent, bridge, manifest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "checksum"
FAKE = Path(__file__).with_name("fake_agent.py")
GOOD = EXAMPLE / "checksum.zig"
SWAPPED = ROOT / "fixtures" / "adler32_swapped.zig"


def stub_unit(tmp_path: Path) -> manifest.Manifest:
    shutil.copy(EXAMPLE / "checksum.py", tmp_path / "checksum.py")
    m_path, _, _ = bridge.bridge(tmp_path / "checksum.py", "adler32", returns="u32")
    # Keep the suite fast: fewer cases than the bridge default.
    m_path.write_text(m_path.read_text().replace("cases = 500", "cases = 60"))
    return manifest.load(native_only(m_path))


def fake(*rounds: str) -> str:
    return shlex.join([sys.executable, str(FAKE), *rounds])


def test_second_round_fixes_the_port_using_feedback(tmp_path: Path) -> None:
    m = stub_unit(tmp_path)
    result = agent.loop(m, fake(str(SWAPPED), str(GOOD)), rounds=3)
    assert result.passed
    assert [r.gate_passed for r in result.rounds] == [False, True]

    first = (m.evidence_dir / "agent" / "round-1-prompt.md").read_text()
    retry = (m.evidence_dir / "agent" / "round-2-prompt.md").read_text()
    assert "def adler32(data: bytes) -> int:" in first
    assert "export fn adler32(a0_ptr: [*]const u8, a0_len: usize) u32" in first
    assert "recorded-replay" in retry and "expected=" in retry, "failures must be fed back"


def test_gives_up_after_the_round_limit(tmp_path: Path) -> None:
    result = agent.loop(stub_unit(tmp_path), fake(str(SWAPPED)), rounds=2)
    assert not result.passed
    assert len(result.rounds) == 2


def test_edits_to_the_reference_are_reverted_and_fail_the_round(tmp_path: Path) -> None:
    m = stub_unit(tmp_path)
    original = m.source_file.read_text()
    result = agent.loop(m, fake(f"tamper:{GOOD}", str(GOOD)), rounds=3)
    assert m.source_file.read_text() == original
    assert result.rounds[0].tampered == ["checksum.py"]
    assert result.rounds[0].gate_passed, "the port itself was fine"
    assert result.passed and len(result.rounds) == 2, "a clean round is required to finish"
    retry = (m.evidence_dir / "agent" / "round-2-prompt.md").read_text()
    assert "checksum.py" in retry and "Reverted" in retry


def test_agent_cannot_enable_its_own_port(tmp_path: Path) -> None:
    m = stub_unit(tmp_path)
    m.evidence_dir.mkdir(parents=True, exist_ok=True)
    result = agent.loop(m, fake(f"enable:{GOOD}"), rounds=1)
    assert result.passed
    assert not (m.evidence_dir / "enabled").exists()
