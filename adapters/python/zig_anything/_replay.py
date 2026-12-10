"""Replay worker, run in a child process.

A Zig safety panic (ReleaseSafe) or a segfault (ReleaseFast) aborts the whole
process. Running the native code here keeps the harness alive, so a crash
becomes evidence instead of killing verification.

Usage: python -m zig_anything._replay <manifest> <lib> <cases.jsonl>
Writes one JSON result per case to stdout, flushed as it goes, so the parent
knows exactly which case was running when a crash happened.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import ffi, manifest, recorder


def main() -> None:
    m = manifest.load(sys.argv[1])
    call = ffi.bind(m, Path(sys.argv[2]))
    for case in recorder.read_cases(Path(sys.argv[3])):
        if "error" in case:
            continue
        args = [recorder.decode(a) for a in case["args"]]
        print(
            json.dumps({"case": case["case"], "result": recorder.encode(call(*args))}), flush=True
        )


if __name__ == "__main__":
    main()
