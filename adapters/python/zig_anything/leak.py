"""Leak check (the doc's gate 4): replay the corpus under std.testing.allocator.

Python cannot see Zig allocations, so this step is Zig. The harness writes
`cases.bin` and a generated `leak_test.zig` (see `zigtest.py`) that swaps
`za.allocator` for `std.testing.allocator`, calls the port on every case, and
fails if any allocation is not freed; the testing allocator reports where it
was made.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from . import toolchain, zigtest
from .manifest import Manifest


@dataclass
class LeakResult:
    passed: bool
    leaks: int
    detail: str


def test_command(m: Manifest, test_file) -> list[str]:
    """`zig test` with the generated file as root, and the port and `za` as modules."""
    return [
        *toolchain.zig_cmd(),
        "test",
        "--dep",
        "za",
        "--dep",
        "port",
        f"-Mroot={test_file}",
        *toolchain.port_module_flags(m, name="port"),
        "--cache-dir",
        str(m.evidence_dir / "zig-cache"),
    ]


def check(m: Manifest, cases: list[dict]) -> LeakResult:
    work = m.evidence_dir / "leak"
    work.mkdir(parents=True, exist_ok=True)
    (work / "cases.bin").write_bytes(zigtest.encode_cases(m, cases))
    test_file = work / "leak_test.zig"
    test_file.write_text(zigtest.leak_test(m))

    nonce = zigtest.new_nonce()
    proc = subprocess.run(
        test_command(m, test_file),
        check=False,
        capture_output=True,
        text=True,
        env=zigtest.env_with(nonce),
    )
    log = proc.stdout + proc.stderr
    (work / "leak_test.log").write_text(log)

    leaks = len(re.findall(r"\bleaked\b", log))
    if proc.returncode == 0 and zigtest.completed(log, cases, nonce):
        return LeakResult(True, 0, "")
    if proc.returncode == 0:
        return LeakResult(False, 0, "leak test exited before replaying every case")
    if leaks:
        where = next((ln.strip() for ln in log.splitlines() if m.target_file.name in ln), "")
        loc = re.search(rf"{re.escape(m.target_file.name)}:\d+:\d+", where)
        return LeakResult(
            False,
            leaks,
            f"{leaks} allocation(s) not freed"
            + (f"; first allocated at {loc.group(0)}" if loc else "")
            + "; see leak/leak_test.log",
        )
    first = next((ln.strip() for ln in log.splitlines() if "error" in ln), "leak test failed")
    return LeakResult(False, 0, first)
