"""Verification Engine (CONCEPT.md section 8.6), levels V0 and V2 for the MVP.

V0: the Zig target compiles in every configured build mode.
V2: every recorded case replays with the same result as the Python reference.
Running V2 under both ReleaseSafe and ReleaseFast is the doc's gate 5: code
that relies on undefined behavior tends to diverge between the two modes.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import recorder, toolchain
from .manifest import Manifest


@dataclass
class ModeResult:
    mode: str
    compiled: bool = False
    replayed: int = 0
    mismatches: int = 0
    crashed: bool = False
    crash_case: int | None = None
    detail: str = ""
    counterexamples: list[dict[str, Any]] = field(default_factory=list)

    @property
    def exact(self) -> bool:
        """Compiled, no crash, and every case matched: what level V2 means."""
        return self.compiled and not self.crashed and self.mismatches == 0

    def accepted(self, require_zero_mismatches: bool) -> bool:
        """Policy from the manifest. A crash or a build failure is never acceptable."""
        if require_zero_mismatches:
            return self.exact
        return self.compiled and not self.crashed


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(m: Manifest) -> dict[str, Any]:
    return {
        "target_sha256": _sha256(m.target_file),
        "cases_sha256": _sha256(m.recorded_cases),
        "build_modes": list(m.build_modes),
    }


def report_path(m: Manifest) -> Path:
    return m.evidence_dir / "verification" / "report.json"


class NotVerified(RuntimeError):
    pass


def require_passed(m: Manifest) -> dict[str, Any]:
    """Return the verification report if it passed and still matches the current inputs."""
    path = report_path(m)
    if not path.exists():
        raise NotVerified(f"{m.id}: not verified yet; run `zig-anything verify` first")
    report = json.loads(path.read_text())
    if not report.get("passed"):
        raise NotVerified(f"{m.id}: last verification FAILED; fix the port and verify again")
    if not m.recorded_cases.exists() or report.get("inputs") != fingerprint(m):
        raise NotVerified(
            f"{m.id}: port, recorded cases or build modes changed since "
            "the last verification; run `zig-anything verify` again"
        )
    return report


def verify_mode(
    m: Manifest, mode: str, cases: list[dict[str, Any]], cases_path: Path | None = None
) -> ModeResult:
    """Build `mode` and replay the cases stored at `cases_path` (default: the recorded corpus)."""
    cases_path = cases_path or m.recorded_cases
    r = ModeResult(mode)
    try:
        lib = toolchain.build(m, mode)
        r.compiled = True
    except toolchain.BuildError as e:
        r.detail = str(e)
        return r

    proc = subprocess.run(
        [sys.executable, "-m", "zig_anything._replay", str(m.path), str(lib), str(cases_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    expected = {c["case"]: c for c in cases if "error" not in c}
    seen: set[int] = set()
    garbled = ""
    for line in proc.stdout.splitlines():
        try:
            got = json.loads(line)
            n = got["case"]
        except (ValueError, KeyError, TypeError):
            garbled = garbled or line[:80]
            continue
        if n not in expected or n in seen:
            garbled = garbled or line[:80]
            continue
        seen.add(n)
        r.replayed += 1
        want = expected[n]["result"]
        if got["result"] != want:
            r.mismatches += 1
            r.counterexamples.append(
                {
                    "mode": mode,
                    "case": n,
                    "args": expected[n]["args"],
                    "expected": want,
                    "actual": got["result"],
                }
            )

    pending = sorted(set(expected) - seen)
    if proc.returncode == 0 and (pending or garbled):
        # Exit code 0 is not proof: a port can end the process early, or write
        # to stdout itself. Every expected case must have exactly one result.
        r.crashed = True
        r.crash_case = pending[0] if pending else None
        r.detail = (
            f"replay ended at case {pending[0]} with exit code 0 "
            f"({len(seen)} of {len(expected)} cases returned)"
            if pending
            else f"unexpected output on stdout: {garbled!r}"
        )
    elif proc.returncode != 0:
        r.crashed = True
        r.crash_case = pending[0] if pending else None
        # Prefer Zig's own panic message over the last stack-trace frame.
        lines = proc.stderr.strip().splitlines()
        panics = [ln for ln in lines if "panic:" in ln]
        r.detail = (panics or lines or [f"exit code {proc.returncode}"])[
            0 if panics else -1
        ].strip()
    return r


def verify(m: Manifest) -> dict[str, Any]:
    if not m.recorded_cases.exists():
        recorder.record(m)
    cases = recorder.read_cases(m.recorded_cases)
    results = [verify_mode(m, mode, cases) for mode in m.build_modes]
    strict = m.require_zero_mismatches

    report = {
        "migration": m.id,
        "levels": {
            "V0_compilation": all(r.compiled for r in results),
            "V2_recorded_replay": all(r.exact for r in results),
        },
        "require_zero_mismatches": strict,
        "cases_recorded": len(cases),
        "cases_skipped_reference_error": sum(1 for c in cases if "error" in c),
        "modes": [
            {k: v for k, v in asdict(r).items() if k != "counterexamples"}
            | {"passed": r.accepted(strict)}
            for r in results
        ],
        "passed": all(r.accepted(strict) for r in results),
        # Fingerprint of what was verified; bench refuses a stale report.
        "inputs": fingerprint(m),
    }

    out = report_path(m).parent
    out.mkdir(parents=True, exist_ok=True)
    report_path(m).write_text(json.dumps(report, indent=2) + "\n")
    with (out / "counterexamples.jsonl").open("w") as f:
        for r in results:
            for ce in r.counterexamples:
                f.write(json.dumps(ce) + "\n")
    return report
