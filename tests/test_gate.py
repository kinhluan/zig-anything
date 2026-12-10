"""gate must accept a real port and refuse stubs, unformatted code and memorised answers."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from conftest import native_only

from zig_anything import bridge, gate, manifest, recorder

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "checksum"


def unit(tmp_path: Path, zig_source: str) -> manifest.Manifest:
    for name in ("checksum.py", "zig-anything.toml"):
        shutil.copy(EXAMPLE / name, tmp_path / name)
    (tmp_path / "checksum.zig").write_text(zig_source)
    return manifest.load(native_only(tmp_path / "zig-anything.toml"))


def checks(report: dict) -> dict[str, bool]:
    return {c["name"]: c["passed"] for c in report["checks"]}


def test_real_port_passes_every_check(tmp_path: Path) -> None:
    report = gate.gate(unit(tmp_path, (EXAMPLE / "checksum.zig").read_text()))
    assert report["passed"], report


def test_bridge_stub_is_refused(tmp_path: Path) -> None:
    shutil.copy(EXAMPLE / "checksum.py", tmp_path / "checksum.py")
    m_path, _, _ = bridge.bridge(tmp_path / "checksum.py", "adler32", returns="u32")
    c = checks(gate.gate(manifest.load(native_only(m_path))))
    assert not c["not-a-stub"]
    assert c["zig-fmt"], "bridge must emit zig-fmt-clean stubs"


def test_unformatted_port_is_refused(tmp_path: Path) -> None:
    messy = (EXAMPLE / "checksum.zig").read_text().replace("    var a: u32 = 1;", "var a:u32=1;")
    c = checks(gate.gate(unit(tmp_path, messy)))
    assert not c["zig-fmt"]
    assert c["recorded-replay"]


def test_pasted_answer_is_refused_even_though_every_replay_passes(tmp_path: Path) -> None:
    src = (ROOT / "fixtures" / "adler32_pasted_vector.zig").read_text()
    c = checks(gate.gate(unit(tmp_path, src)))
    assert c["recorded-replay"] and c["fresh-cases"]
    assert not c["no-pasted-answers"]


def _fnv1a(data: bytes) -> int:
    h = 0xCBF29CE484222325
    for byte in data:
        h = ((h ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def memorising_port(m: manifest.Manifest) -> str:
    """A Zig 'port' that is only a lookup table of the recorded corpus."""
    recorder.record(m)
    table = {}
    for case in recorder.read_cases(m.recorded_cases):
        table[_fnv1a(recorder.decode(case["args"][0]))] = case["result"]
    prongs = "".join(f"        {k} => {v},\n" for k, v in sorted(table.items()))
    return (
        "fn key(p: [*]const u8, n: usize) u64 {\n"
        "    var h: u64 = 0xcbf29ce484222325;\n"
        "    for (p[0..n]) |c| {\n"
        "        h ^= c;\n"
        "        h *%= 0x100000001b3;\n"
        "    }\n"
        "    return h;\n"
        "}\n\n"
        "export fn adler32(ptr: [*]const u8, len: usize) u32 {\n"
        "    return switch (key(ptr, len)) {\n"
        f"{prongs}"
        "        else => 0,\n"
        "    };\n"
        "}\n"
    )


def test_memorised_corpus_passes_replay_but_fails_the_gate(tmp_path: Path) -> None:
    m = unit(tmp_path, "")
    m.target_file.write_text(memorising_port(m))
    c = checks(gate.gate(m))
    assert c["recorded-replay"], "the lookup table reproduces every recorded case"
    assert not c["fresh-cases"]
    assert not c["no-pasted-answers"]


def test_leaking_port_is_refused_even_though_every_replay_passes(tmp_path: Path) -> None:
    c = checks(gate.gate(unit(tmp_path, (ROOT / "fixtures" / "adler32_leak.zig").read_text())))
    assert c["recorded-replay"] and c["fresh-cases"]
    assert not c["no-leaks"]


def test_port_that_frees_what_it_allocates_passes(tmp_path: Path) -> None:
    report = gate.gate(unit(tmp_path, (ROOT / "fixtures" / "adler32_alloc_ok.zig").read_text()))
    assert report["passed"], report


def test_allocating_behind_za_is_refused(tmp_path: Path) -> None:
    c = checks(
        gate.gate(unit(tmp_path, (ROOT / "fixtures" / "adler32_heap_direct.zig").read_text()))
    )
    assert c["recorded-replay"]
    assert not c["no-escape-hatches"]


def test_pasted_check_ignores_constants_shared_with_the_reference(tmp_path: Path) -> None:
    m = unit(tmp_path, (EXAMPLE / "checksum.zig").read_text())
    fake_cases = [{"case": 0, "result": 65521}, {"case": 1, "result": 5552}]
    assert gate.pasted_answers(m, fake_cases) == []


def test_port_that_ends_the_process_early_is_refused(tmp_path: Path) -> None:
    """Exit code 0 is not proof: every expected case must come back."""
    port = (ROOT / "fixtures" / "adler32_early_exit.zig").read_text()
    report = gate.gate(unit(tmp_path, port))
    c = checks(report)
    assert not report["passed"]
    assert not c["recorded-replay"] and not c["fresh-cases"]
    assert not c["no-leaks"] and not c["cross-arch"]
    detail = next(x["detail"] for x in report["checks"] if x["name"] == "recorded-replay")
    assert "exit code 0" in detail


@pytest.mark.parametrize(
    "source, found",
    [
        ("const a = std.heap.page_allocator;", ["heap"]),
        ("const s = std; const a = s.heap.page_allocator;", ["heap"]),
        ('const a = @import("std").heap.c_allocator;', ["c_allocator", "heap"]),
        ("const p = std.c.malloc(4);", ["c", "malloc"]),
        ('extern "c" fn malloc(n: usize) ?*anyopaque;', ["extern fn"]),
        ('const x = "//"; const a = std.heap.page_allocator;', ["heap"]),
        ("const q = '\"'; const a = std.heap.page_allocator;", ["heap"]),
        ("if (len > 9) std.process.exit(0);", ["exit", "process"]),
        ("const e = std.os.environ;", ["environ", "os"]),
        ('const t = @embedFile(".zig-anything/x/replay_test.zig");', ["@embedFile"]),
        ('const h = @field(std, "heap");', ["@field"]),
        ('const other = @import("../secrets.zig");', ['@import("../secrets.zig")']),
        ('asm volatile ("svc #0");', ["asm"]),
        ('const n = std.testing.environ.getPosix("ZIG_ANYTHING_NONCE");', ["environ", "testing"]),
        ('std.debug.print("zig-anything: completed", .{});', ["debug"]),
        ("const d = std.debug; d.print(done, .{});", ["debug"]),
        ("const a = std\n    .heap\n    .page_allocator;", ["heap"]),
        ("const e = std . process . exit;", ["exit", "process"]),
        ('const v = std.c.getenv("X");', ["c", "getenv"]),
        ("std.posix.exit(0);", ["exit", "posix"]),
        ('const a = std.@"heap".page_allocator;', ["heap"]),
        ('const a = std.@"he\\x61p".page_allocator;', ['@"']),
        ("const d = std.DynLib;", ["DynLib"]),
        ("std.debug.assert(len < 10);", []),
        ("const r = std.math.log2(x);", []),
        ("var heap: [16]u32 = undefined; // not std.heap", []),
        ('const msg = "std.heap";', []),
        ("const a = za.allocator;", []),
        ('const builtin = @import("builtin"); const t = builtin.os.tag;', []),
        ('const za = @import("za"); const std = @import("std");', []),
    ],
)
def test_escape_hatches_are_found(source: str, found: list[str]) -> None:
    assert gate.escape_hatches(source) == found


HEX = ROOT / "examples" / "hexlify"


def hexlify_unit(tmp_path: Path, zig_source: str) -> manifest.Manifest:
    for name in ("hexlify.py", "zig-anything.toml"):
        shutil.copy(HEX / name, tmp_path / name)
    (tmp_path / "hexlify.zig").write_text(zig_source)
    return manifest.load(native_only(tmp_path / "zig-anything.toml"))


def test_bytes_return_port_passes_every_check(tmp_path: Path) -> None:
    report = gate.gate(hexlify_unit(tmp_path, (HEX / "hexlify.zig").read_text()))
    assert report["passed"], report


def test_oversize_bytes_allocation_passes_replay_and_fails_leaks(tmp_path: Path) -> None:
    src = (ROOT / "fixtures" / "hexlify_oversize_alloc.zig").read_text()
    c = checks(gate.gate(hexlify_unit(tmp_path, src)))
    assert c["recorded-replay"] and c["fresh-cases"]
    assert not c["no-leaks"]


def test_pasted_bytes_literal_is_the_whole_string(tmp_path: Path) -> None:
    raw = bytes.fromhex("0011223344556677")
    src = tmp_path / "ref.py"
    src.write_text("def hexlify(data: bytes) -> bytes:\n    return data\n")
    zig = tmp_path / "port.zig"
    zig.write_text(f'const pasted = "{raw.hex()}";\n')
    m = manifest.Manifest(
        path=tmp_path / "zig-anything.toml",
        id="hexlify",
        source_file=src,
        source_symbol="hexlify",
        target_file=zig,
        target_symbol="hexlify",
        args=["bytes"],
        returns="bytes",
    )
    cases = [{"case": 0, "result": {"hex": raw.hex()}}]
    assert gate.pasted_answers(m, cases) == [raw.hex()]

    zig.write_text('const digits = "0123456789abcdef";\n')
    assert gate.pasted_answers(m, cases) == [], "the hex alphabet is not a recorded result"

    zig.write_text(f'// "{raw.hex()}"\nconst digits = "0123456789abcdef";\n')
    assert gate.pasted_answers(m, cases) == []

    zig.write_text('const pasted = "\\x00\\x11\\x22\\x33\\x44\\x55\\x66\\x77";\n')
    assert gate.pasted_answers(m, cases) == [raw.hex()]

    src.write_text(
        f'def hexlify(data: bytes) -> bytes:\n    known = "{raw.hex()}"\n    return data\n'
    )
    assert gate.pasted_answers(m, cases) == []

    short = [{"case": 0, "result": {"hex": "00"}}]
    zig.write_text('const s = "\\x00";\n')
    assert gate.pasted_answers(m, short) == []


def test_completion_line_needs_this_runs_nonce() -> None:
    from zig_anything import zigtest

    cases = [{"case": 0, "result": 1}, {"case": 1, "result": 2}]
    nonce = zigtest.new_nonce()
    line = zigtest.DONE.format(count=2, nonce=nonce)
    assert zigtest.completed(line, cases, nonce)
    assert not zigtest.completed(line, cases, zigtest.new_nonce()), "a forged line has no nonce"
    assert not zigtest.completed(zigtest.DONE.format(count=1, nonce=nonce), cases, nonce)
