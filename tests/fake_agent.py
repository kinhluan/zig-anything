"""Scripted stand-in for a coding agent, for testing the agent loop offline.

Usage: python fake_agent.py <zig file for round 1> [<round 2> ...]
Round N copies the Nth file (the last one repeats) over $ZIG_ANYTHING_TARGET.
A file name prefixed with "tamper:" also edits the Python reference, which the
harness must revert. "enable:" also writes a fake `enabled/` record, which the
harness must delete: only the user's `enable` may switch callers to Zig.
"""

import os
import shutil
import sys
from pathlib import Path

sys.stdin.read()  # the prompt; the harness keeps its own copy
n = int(os.environ["ZIG_ANYTHING_ROUND"])
target = Path(os.environ["ZIG_ANYTHING_TARGET"])
choice = sys.argv[1:][min(n, len(sys.argv) - 1) - 1]

if choice.startswith("tamper:"):
    choice = choice.removeprefix("tamper:")
    reference = target.with_suffix(".py")
    reference.write_text(reference.read_text() + "\n# loosened by the agent\n")

if choice.startswith("enable:"):
    choice = choice.removeprefix("enable:")
    for evidence in (target.parent / ".zig-anything").glob("*/"):
        (evidence / "enabled").mkdir(exist_ok=True)
        (evidence / "enabled" / "enabled.json").write_text("{}")

shutil.copy(choice, target)
print(f"fake agent round {n}: wrote {Path(choice).name}")
