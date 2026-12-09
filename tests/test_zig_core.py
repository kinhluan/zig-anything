"""The Zig core builds and its own tests pass under the pinned compiler."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_zig_build_test() -> None:
    p = subprocess.run(
        [sys.executable, "-m", "ziglang", "build", "test"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert p.returncode == 0, p.stderr
