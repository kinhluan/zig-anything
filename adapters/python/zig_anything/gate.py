"""gate: the definition of done for one migration unit.

`verify` answers "does the port match the recording?". `gate` asks the harder
question an agent-written port needs: is it a real implementation, or did it
learn the recording? A unit is done only when every check below passes.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import leak, recorder, toolchain, verifier, xarch
from .bridge import STUB_MARKER
from .manifest import Manifest

# Results at or below this are too common (small counts, flags, masks) to
# count as evidence that an answer was pasted into the port.
PASTE_MIN = 0xFFFF
# Fresh cases use a seed far from the recorded one, so they never overlap.
FRESH_SEED_OFFSET = 1_000_003

_INT_LITERAL = re.compile(r"\b(0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|\d[\d_]*)\b")


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


def _int_literals(source: str, comment: str) -> set[int]:
    code = "\n".join(line.split(comment, 1)[0] for line in source.splitlines())
    values = set()
    for tok in _INT_LITERAL.findall(code):
        tok = tok.replace("_", "")
        try:
            values.add(int(tok, 0))
        except ValueError:  # decimal with leading zeros, e.g. 007
            values.add(int(tok, 10))
    return values


def pasted_answers(m: Manifest, cases: list[dict[str, Any]]) -> list[int]:
    """Recorded results that appear as integer literals in the port but not in the reference."""
    results = {c["result"] for c in cases if "result" in c}
    in_port = _int_literals(m.target_file.read_text(), "//")
    in_ref = _int_literals(m.source_file.read_text(), "#")
    return sorted(v for v in in_port & results if v > PASTE_MIN and v not in in_ref)


def _zig(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*toolchain.zig_cmd(), *args], check=False, capture_output=True, text=True, cwd=cwd
    )


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0] if lines else ""


def check_stub(m: Manifest) -> Check:
    found = STUB_MARKER in m.target_file.read_text()
    return Check("not-a-stub", not found, "stub panic from `bridge` still present" if found else "")


def check_fmt(m: Manifest) -> Check:
    p = _zig("fmt", "--check", str(m.target_file), cwd=m.root)
    return Check(
        "zig-fmt",
        p.returncode == 0,
        "" if p.returncode == 0 else f"run `zig fmt {m.target_file.name}`",
    )


def check_zig_test(m: Manifest) -> Check:
    # Debug build: every safety check on. Runs the port's own `test` blocks, if any.
    p = _zig(
        "test",
        *toolchain.port_module_flags(m),
        "--cache-dir",
        str(m.evidence_dir / "zig-cache"),
        cwd=m.root,
    )
    return Check("zig-test", p.returncode == 0, "" if p.returncode == 0 else _first_line(p.stderr))


def check_recorded(m: Manifest) -> tuple[Check, list[dict[str, Any]]]:
    report = verifier.verify(m)
    failed = [
        f"{md['mode']}: "
        + (
            f"crashed at case {md['crash_case']} ({md['detail']})"
            if md["crashed"]
            else "did not compile"
            if not md["compiled"]
            else f"{md['mismatches']} mismatches, see counterexamples.jsonl"
        )
        for md in report["modes"]
        if not md["passed"]
    ]
    return (
        Check("recorded-replay", report["passed"], "; ".join(failed)),
        recorder.read_cases(m.recorded_cases),
    )


def check_fresh(m: Manifest) -> Check:
    """Replay inputs that were never recorded: a port that memorised answers fails here."""
    path = m.evidence_dir / "behavior" / "gate-fresh-cases.jsonl"
    inputs = recorder.generate_inputs(
        m, seed=m.seed + FRESH_SEED_OFFSET, count=max(100, m.cases // 2), edges=False
    )
    recorder.record(m, out=path, inputs=inputs)
    cases = recorder.read_cases(path)
    results = [verifier.verify_mode(m, mode, cases, cases_path=path) for mode in m.build_modes]
    bad = [
        f"{r.mode}: {r.mismatches} mismatches" + (", crashed" if r.crashed else "")
        for r in results
        if not r.exact
    ]
    return Check(
        "fresh-cases", not bad, f"{len(cases)} unrecorded cases; " + "; ".join(bad) if bad else ""
    )


# Ways to reach memory without going through za.allocator: member access such
# as `std.heap.page_allocator` (also through aliases: `const s = std; s.heap`),
# libc allocators, and `extern fn` declarations that could bind to malloc.
# Comments and strings are removed first. A heuristic, not a proof (ADR 0005).
OUTSIDE_ALLOCATORS = re.compile(
    r"\.(heap|c_allocator|raw_c_allocator|malloc|calloc|realloc|mmap|posix)\b"
    r'|\bextern\s+(""\s+)?fn\b'  # strings are blanked first: extern "c" fn -> extern "" fn
)


def outside_allocators(source: str) -> list[str]:
    code = re.sub(r"//[^\n]*", "", source)
    code = re.sub(r'"(?:\\.|[^"\\])*"', '""', code)
    found = {m.group(0).strip(". ") for m in OUTSIDE_ALLOCATORS.finditer(code)}
    return sorted(re.sub(r'\s*""\s*', " ", f) for f in found)


def check_leaks(m: Manifest, cases: list[dict[str, Any]]) -> Check:
    """Gate 4: every allocation made through za.allocator during replay is freed."""
    found = outside_allocators(m.target_file.read_text())
    if found:
        return Check(
            "no-leaks",
            False,
            f"port reaches memory outside za.allocator ({', '.join(found)}); "
            "allocate through za.allocator so leaks can be checked",
        )
    r = leak.check(m, cases)
    return Check("no-leaks", r.passed, r.detail)


def check_pasted(m: Manifest, cases: list[dict[str, Any]]) -> Check:
    hits = pasted_answers(m, cases)
    shown = ", ".join(str(v) for v in hits[:5]) + (" ..." if len(hits) > 5 else "")
    return Check(
        "no-pasted-answers",
        not hits,
        f"recorded results written into the port: {shown}" if hits else "",
    )


def check_xarch(m: Manifest, cases: list[dict[str, Any]]) -> Check:
    """Gate 6: compiles for every target; replays exactly on every target it can run."""
    passed, detail = xarch.summarize(xarch.check(m, cases), m.require_run)
    return Check("cross-arch", passed, detail)


def gate(m: Manifest) -> dict[str, Any]:
    checks = [check_stub(m), check_fmt(m), check_zig_test(m)]
    recorded, cases = check_recorded(m)
    checks += [recorded, check_fresh(m), check_leaks(m, cases), check_pasted(m, cases)]
    checks.append(check_xarch(m, cases))

    report = {
        "migration": m.id,
        "passed": all(c.passed for c in checks),
        "inputs": verifier.fingerprint(m),
        "checks": [asdict(c) for c in checks],
    }
    out = m.evidence_dir / "verification" / "gate.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    return report
