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
    code = _uncommented(source, comment)
    values = set()
    for tok in _INT_LITERAL.findall(code):
        tok = tok.replace("_", "")
        try:
            values.add(int(tok, 0))
        except ValueError:  # decimal with leading zeros, e.g. 007
            values.add(int(tok, 10))
    return values


def _uncommented(source: str, comment: str) -> str:
    return "\n".join(line.split(comment, 1)[0] for line in source.splitlines())


def _decode_zig_string(body: str) -> bytes | None:
    """Decode the inside of one Zig string literal. None if an escape is unknown."""
    out = bytearray()
    i = 0
    simple = {"n": b"\n", "r": b"\r", "t": b"\t", "\\": b"\\", "0": b"\0", '"': b'"', "'": b"'"}
    while i < len(body):
        if body[i] != "\\":
            out += body[i].encode()
            i += 1
            continue
        if i + 1 >= len(body):
            return None
        esc = body[i + 1]
        if esc in simple:
            out += simple[esc]
            i += 2
            continue
        if esc == "x" and i + 3 < len(body):
            try:
                out.append(int(body[i + 2 : i + 4], 16))
            except ValueError:
                return None
            i += 4
            continue
        if esc == "u" and body.startswith("{", i + 2):
            end = body.find("}", i + 3)
            if end < 0:
                return None
            try:
                out += chr(int(body[i + 3 : end], 16)).encode()
            except (ValueError, OverflowError, UnicodeEncodeError):
                return None
            i = end + 1
            continue
        return None
    return bytes(out)


def _string_literals(source: str, comment: str) -> set[bytes]:
    """Whole string literals. A hex alphabet must not count as every shorter result."""
    code = _uncommented(source, comment)
    found = set()
    for tok in re.findall(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', code):
        decoded = _decode_zig_string(tok[1:-1])
        if decoded is not None:
            found.add(decoded)
    return found


def pasted_answers(m: Manifest, cases: list[dict[str, Any]]) -> list[int | str]:
    """Recorded results written into the port as literals, and not into the reference.

    Integers must be above 65535. Bytes must be at least 4 bytes and equal a whole
    string literal: a substring scan would flag the hex digits in a correct port.
    """
    results = {c["result"] for c in cases if isinstance(c.get("result"), int)}
    in_port = _int_literals(m.target_file.read_text(), "//")
    in_ref = _int_literals(m.source_file.read_text(), "#")
    hits: list[int | str] = sorted(
        v for v in in_port & results if v > PASTE_MIN and v not in in_ref
    )

    blobs = _string_literals(m.target_file.read_text(), "//")
    ref_blobs = _string_literals(m.source_file.read_text(), "#")
    seen: set[str] = set()
    for case in cases:
        result = case.get("result")
        if not isinstance(result, dict) or "hex" not in result:
            continue
        raw = bytes.fromhex(result["hex"])
        # The corpus stores hex text, so a pasted answer may be that text or the
        # bytes themselves (`"0011"` versus `"\x00\x11"`).
        encoded = result["hex"].encode()
        if len(raw) < 4 or result["hex"] in seen:
            continue
        if raw not in blobs and encoded not in blobs:
            continue
        if raw in ref_blobs or encoded in ref_blobs:
            continue
        seen.add(result["hex"])
        hits.append(result["hex"])
    return hits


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


# One pass over the source, so a "//" inside a string cannot hide the code after
# it: string and char literals become empty, comments and multiline string lines
# disappear. @import paths are read before strings are blanked.
_TOKENS = re.compile(r'"(?:\\.|[^"\\\n])*"' r"|'(?:\\.|[^'\\\n])*'" r"|//[^\n]*" r"|\\\\[^\n]*")
_IMPORT = re.compile(r'@import\(\s*"([^"]*)"\s*\)')
ALLOWED_IMPORTS = {"std", "za", "builtin"}

# Routes around the harness: memory outside za.allocator (so leaks go unseen),
# the process, environment (where the nonce is), files, stderr and raw system
# calls (so results or the completion line could be forged), and builtins that
# reach outside the port.
# Member access is matched, so aliases (`const s = std; s.heap`) are caught and
# a local named `heap` is not. A heuristic, not a proof (ADRs 0005, 0008).
ESCAPE_HATCHES = re.compile(
    r"\.(heap|c_allocator|raw_c_allocator|malloc|calloc|realloc|mmap|posix|process|fs|Io|io|Thread)\b"
    r"|\.(testing|environ|getenv|exit|abort|log|start|DynLib|dynamic_library)\b"
    r'|@"'  # a quoted identifier left after unquoting: not a plain name
    r"|\.c(?=\.)|\.os\b(?!\.tag\b)"
    # Output: the generated tests' completion line goes to stderr, so a port
    # must not write there. Only std.debug.assert is allowed, so an alias such
    # as `const d = std.debug;` is refused too.
    r"|\.debug\b(?!\.assert\b)"
    r"|@(cImport|cInclude|embedFile|field|extern|export|syscall)\b"
    r"|\b(asm|extern\s+fn|extern\s+\"\"\s+fn)\b"
)


def _code_only(source: str) -> str:
    def blank(tok: re.Match[str]) -> str:
        t = tok.group(0)
        return '""' if t.startswith('"') else "''" if t.startswith("'") else ""

    # `std\n    .heap` and `std . heap` are std.heap: zig fmt keeps a chain split
    # across lines, so join member access before matching.
    return re.sub(r"\s*\.\s*", ".", _TOKENS.sub(blank, source))


def escape_hatches(source: str) -> list[str]:
    # @"name" is a quoted identifier: std.@"heap" is std.heap. Unquote first, so
    # blanking strings cannot hide the name.
    source = re.sub(r'@"([A-Za-z_][A-Za-z0-9_]*)"', r"\1", source)
    no_comments = _TOKENS.sub(lambda t: t.group(0) if t.group(0)[0] in "\"'" else "", source)
    found = {
        f'@import("{path}")' for path in _IMPORT.findall(no_comments) if path not in ALLOWED_IMPORTS
    }
    for hit in ESCAPE_HATCHES.finditer(_code_only(source)):
        found.add(re.sub(r'\s*""\s*', " ", hit.group(0)).strip(". "))
    return sorted(found)


def check_escape_hatches(m: Manifest) -> Check:
    found = escape_hatches(m.target_file.read_text())
    return Check(
        "no-escape-hatches",
        not found,
        f"port reaches outside its inputs and za.allocator: {', '.join(found)}" if found else "",
    )


def check_leaks(m: Manifest, cases: list[dict[str, Any]]) -> Check:
    """Gate 4: every allocation made through za.allocator during replay is freed."""
    r = leak.check(m, cases)
    return Check("no-leaks", r.passed, r.detail)


def _show_paste(value: int | str) -> str:
    text = str(value)
    return text if len(text) <= 32 else text[:32] + "..."


def check_pasted(m: Manifest, cases: list[dict[str, Any]]) -> Check:
    hits = pasted_answers(m, cases)
    shown = ", ".join(_show_paste(v) for v in hits[:5]) + (" ..." if len(hits) > 5 else "")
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
    checks = [check_stub(m), check_fmt(m), check_escape_hatches(m), check_zig_test(m)]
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
