"""Performance Engine (CONCEPT.md section 8.7), MVP: latency only.

Times the Python reference and each Zig build over the recorded corpus.
Only run this after verification passes: a faster wrong answer is not a result.
"""

from __future__ import annotations

import json
import platform
import sys
import time
from collections.abc import Callable
from typing import Any

from . import ffi, recorder, toolchain, verifier
from .manifest import Manifest


def _time(fn: Callable[..., Any], inputs: list[list[Any]], repeats: int) -> float:
    """Best-of-N wall time for one pass over all inputs, in seconds."""
    best = float("inf")
    for _ in range(repeats):
        t0 = time.perf_counter()
        for args in inputs:
            fn(*args)
        best = min(best, time.perf_counter() - t0)
    return best


def bench(m: Manifest, repeats: int = 5) -> dict[str, Any]:
    verifier.require_passed(m)  # raises NotVerified: no numbers for an unverified port
    cases = [c for c in recorder.read_cases(m.recorded_cases) if "error" not in c]
    inputs = [[recorder.decode(a) for a in c["args"]] for c in cases]
    total_bytes = sum(len(a) for args in inputs for a in args if isinstance(a, bytes))

    baseline = _time(recorder.load_reference(m), inputs, repeats)
    rows = {"python": baseline}
    for mode in m.build_modes:
        rows[f"zig-{mode}"] = _time(ffi.bind(m, toolchain.build(m, mode)), inputs, repeats)

    report = {
        "migration": m.id,
        "environment": {
            "python": sys.version.split()[0],
            "machine": platform.machine(),
            "system": platform.system(),
            "repeats": repeats,
        },
        "workload": {"calls": len(inputs), "bytes": total_bytes},
        "results": {
            name: {
                "seconds": round(s, 6),
                "us_per_call": round(s / len(inputs) * 1e6, 3),
                "speedup_vs_python": round(baseline / s, 1),
            }
            for name, s in rows.items()
        },
    }
    out = m.evidence_dir / "benchmarks"
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
