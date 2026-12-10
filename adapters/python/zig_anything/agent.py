"""Agent loop: hand the port to a coding agent, gate it, feed failures back.

Agent Gateway (CONCEPT.md section 8.5) in its smallest form: any command that
reads a prompt on stdin and edits files in its working directory. The harness
never trusts the agent's report; only `gate` decides.

    zig-anything go <unit> --agent "claude -p --permission-mode acceptEdits" --rounds 3
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import gate, recorder, toolchain
from .manifest import Manifest, zig_params

MAX_COUNTEREXAMPLES = 5
MAX_ARG_CHARS = 80


@dataclass
class Round:
    round: int
    agent_exit: int
    seconds: float
    gate_passed: bool
    failed_checks: list[str] = field(default_factory=list)
    tampered: list[str] = field(default_factory=list)


@dataclass
class LoopResult:
    passed: bool
    rounds: list[Round]


def _short(value: Any) -> str:
    text = json.dumps(value)
    return text if len(text) <= MAX_ARG_CHARS else text[:MAX_ARG_CHARS] + "...(truncated)"


def _zig_signature(m: Manifest) -> str:
    params, ret, _ = zig_params(m.args, m.returns)
    return f"export fn {m.target_symbol}({params}) {ret}"


def first_prompt(m: Manifest) -> str:
    return f"""You are porting one Python function to Zig.
A verification harness will judge the result.

## Task
Edit `{m.target_file.name}` (in the current directory) so that the exported Zig function
`{m.target_symbol}` behaves exactly like the Python function `{m.source_symbol}` in
`{m.source_file.name}`, for every input.

Required C ABI signature (parameter names may differ; types and order may not):

    {_zig_signature(m)}

Each Python `bytes` argument is passed as a pointer and a length. A Python
`bytes` return adds `out_ptr: *[*]u8` and `out_len: *usize`, and the Zig
function returns `void`.

## Python reference ({m.source_file.name})
```python
{m.source_file.read_text().rstrip()}
```

## Current Zig file ({m.target_file.name})
```zig
{m.target_file.read_text().rstrip()}
```

## Rules
- Edit only `{m.target_file.name}`. Changes to any other file are reverted and reported.
- Implement the algorithm. Do not special-case inputs or hard-code results: the harness
  replays inputs you have never seen and scans for pasted answers.
- It must pass in both ReleaseSafe and ReleaseFast: no integer overflow, no out-of-bounds
  access, no undefined behavior. Use wrapping operators (+%, *%) only where Python's
  result is itself reduced so that wrapping cannot change it.
- If you allocate, use `za.allocator` (`const za = @import("za");`). Free every
  allocation before returning, except a `bytes` result: allocate that exact slice,
  store it in `out_ptr` and `out_len`, and do not free it. The harness frees it.
  A result of length 0 must not allocate, and `out_ptr` is not read. Never use a
  `std.heap` allocator directly. The harness replays every case under a
  leak-checking allocator, which also rejects a free whose length is not the
  length you allocated.
- Keep the file `zig fmt` clean. Zig version: 0.17.1.
- You may run `uv run zig-anything gate .` to check your work.
"""


def retry_prompt(m: Manifest, report: dict[str, Any], tampered: list[str]) -> str:
    lines = [
        f"Your Zig port of `{m.source_symbol}` did not pass the gate. Fix `{m.target_file.name}`.",
        "",
        "## Failed checks",
    ]
    for c in report["checks"]:
        if not c["passed"]:
            lines.append(f"- {c['name']}: {c['detail'] or 'failed'}")
    if tampered:
        lines += [
            "",
            "## Reverted",
            "You changed files you must not touch; they were restored: " + ", ".join(tampered),
        ]
    ce_path = m.evidence_dir / "verification" / "counterexamples.jsonl"
    ces = recorder.read_cases(ce_path) if ce_path.exists() else []
    if ces:
        lines += [
            "",
            f"## Counterexamples (first {min(len(ces), MAX_COUNTEREXAMPLES)} of {len(ces)})",
            'Arguments are JSON; bytes are {"hex": ...}.',
        ]
        for ce in ces[:MAX_COUNTEREXAMPLES]:
            lines.append(
                f"- {ce['mode']} case {ce['case']}: args={_short(ce['args'])} "
                f"expected={ce['expected']} actual={ce['actual']}"
            )
    lines += [
        "",
        f"## Current Zig file ({m.target_file.name})",
        "```zig",
        m.target_file.read_text().rstrip(),
        "```",
        "",
        "The rules from the first prompt still apply.",
    ]
    return "\n".join(lines) + "\n"


def _protected(m: Manifest) -> dict[Path, bytes]:
    """Files the agent must not change: the reference, the manifest, the za module."""
    return {p: p.read_bytes() for p in (m.source_file, m.path, toolchain.za_source())}


def _restore(snapshot: dict[Path, bytes]) -> list[str]:
    tampered = []
    for path, content in snapshot.items():
        if not path.exists() or path.read_bytes() != content:
            path.write_bytes(content)
            tampered.append(path.name)
    return tampered


def _drop_enabled(m: Manifest) -> None:
    """Only `enable`, run by the user, may write enabled/: drop whatever is there.

    rmtree refuses a symlink, so unlink one first; any other failure ends the
    loop rather than gating with a record the agent may have planted.
    """
    enabled = m.evidence_dir / "enabled"
    if enabled.is_symlink() or enabled.is_file():
        enabled.unlink()
    elif enabled.exists():
        shutil.rmtree(enabled)


def run_agent(command: str, prompt: str, m: Manifest, n: int, log_dir: Path) -> tuple[int, float]:
    (log_dir / f"round-{n}-prompt.md").write_text(prompt)
    env = os.environ | {"ZIG_ANYTHING_TARGET": str(m.target_file), "ZIG_ANYTHING_ROUND": str(n)}
    t0 = time.monotonic()
    proc = subprocess.run(
        shlex.split(command),
        input=prompt,
        check=False,
        capture_output=True,
        text=True,
        cwd=m.root,
        env=env,
    )
    seconds = time.monotonic() - t0
    (log_dir / f"round-{n}.log").write_text(
        f"$ {command}\nexit {proc.returncode} after {seconds:.1f}s\n\n"
        f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
    )
    return proc.returncode, seconds


def loop(
    m: Manifest,
    command: str,
    rounds: int = 3,
    on_round: Callable[[Round, dict[str, Any]], None] | None = None,
) -> LoopResult:
    log_dir = m.evidence_dir / "agent"
    log_dir.mkdir(parents=True, exist_ok=True)
    snapshot = _protected(m)
    history: list[Round] = []
    report: dict[str, Any] | None = None
    tampered: list[str] = []

    for n in range(1, rounds + 1):
        prompt = first_prompt(m) if report is None else retry_prompt(m, report, tampered)
        exit_code, seconds = run_agent(command, prompt, m, n, log_dir)
        tampered = _restore(snapshot)
        _drop_enabled(m)
        recorder.record(m)  # rebuild the corpus: edits to it cannot help
        report = gate.gate(m)
        r = Round(
            n,
            exit_code,
            round(seconds, 1),
            report["passed"],
            [c["name"] for c in report["checks"] if not c["passed"]],
            tampered,
        )
        history.append(r)
        if on_round:
            on_round(r, report)
        if report["passed"] and not tampered:
            break

    _drop_enabled(m)  # again: nothing the agent left behind may outlive the loop
    result = LoopResult(
        passed=bool(history) and history[-1].gate_passed and not history[-1].tampered,
        rounds=history,
    )
    (log_dir / "history.json").write_text(
        json.dumps(
            {
                "migration": m.id,
                "agent": command,
                "passed": result.passed,
                "rounds": [asdict(r) for r in history],
            },
            indent=2,
        )
        + "\n"
    )
    return result
