"""Enable and disable a gated port: the doc's integration layer, with rollback.

`enable` refuses unless the last `gate` passed for exactly the current port,
recorded cases and build modes. It builds the library once, copies it next to
the evidence and writes `enabled/enabled.json`. The `@accelerate` decorator
(`runtime.py`) reads that record when the module is imported.

`disable` deletes the record: the next import runs Python again. Nothing in
the caller's code changes in either direction.
"""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any

from . import toolchain, verifier
from .manifest import Manifest

ENABLE_MODE = "ReleaseFast"


def enabled_dir(m: Manifest) -> Path:
    return m.evidence_dir / "enabled"


def record_path(m: Manifest) -> Path:
    return enabled_dir(m) / "enabled.json"


def reference_digest(m: Manifest) -> str:
    """Hash of the reference function's syntax tree, decorators excluded.

    Comments, formatting and adding `@accelerate` do not change it; any change
    to the function's code does, and the port then no longer counts as verified.
    """
    tree = ast.parse(m.source_file.read_text())
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == m.source_symbol:
            node.decorator_list = []
            return hashlib.sha256(ast.dump(node).encode()).hexdigest()
    raise LookupError(f"{m.source_file}: no top-level function {m.source_symbol!r}")


def expected_inputs(m: Manifest) -> dict[str, Any]:
    return {**verifier.fingerprint(m), "reference_sha256": reference_digest(m)}


def enable(m: Manifest, mode: str = ENABLE_MODE) -> dict[str, Any]:
    gate_file = m.evidence_dir / "verification" / "gate.json"
    if not gate_file.exists():
        raise verifier.NotVerified(f"{m.id}: not gated yet; run `zig-anything gate` first")
    report = json.loads(gate_file.read_text())
    if not report.get("passed"):
        raise verifier.NotVerified(f"{m.id}: last gate FAILED; fix the port and gate again")
    if not m.recorded_cases.exists() or report.get("inputs") != verifier.fingerprint(m):
        raise verifier.NotVerified(
            f"{m.id}: port, recorded cases or build modes changed since the last gate; "
            "run `zig-anything gate` again"
        )
    if mode not in m.build_modes:
        raise verifier.NotVerified(f"{m.id}: {mode} was not verified (build_modes)")

    built = toolchain.build(m, mode)
    out = enabled_dir(m)
    out.mkdir(parents=True, exist_ok=True)
    lib = out / built.name
    shutil.copy2(built, lib)
    record = {
        "migration": m.id,
        "mode": mode,
        "library": lib.name,
        "library_sha256": hashlib.sha256(lib.read_bytes()).hexdigest(),
        "inputs": expected_inputs(m),
        "enabled_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    record_path(m).write_text(json.dumps(record, indent=2) + "\n")
    return record


def disable(m: Manifest) -> bool:
    """Remove the enabled port. Returns whether one was enabled."""
    existed = record_path(m).exists()
    shutil.rmtree(enabled_dir(m), ignore_errors=True)
    return existed


def status(m: Manifest) -> tuple[Path | None, str]:
    """(library to load, "") when the port may run, else (None, reason Python runs)."""
    path = record_path(m)
    if not path.exists():
        return None, "not enabled"
    # Every step from the unit's folder down to the record must be a real
    # directory inside it: a symlinked .zig-anything or evidence folder would
    # let a record from elsewhere be loaded.
    root = m.root.resolve()
    step = m.root
    for part in path.relative_to(m.root).parts:
        step = step / part
        if step.is_symlink() or root not in step.resolve().parents:
            return None, f"refusing symlinked or relocated {step.name}"
    record = json.loads(path.read_text())
    try:
        current = expected_inputs(m)
    except (OSError, LookupError) as e:
        return None, f"cannot check inputs: {e}"
    if record.get("inputs") != current:
        changed = [k for k, v in current.items() if record.get("inputs", {}).get(k) != v]
        return None, f"changed since enable: {', '.join(changed)}; gate and enable again"
    name = record.get("library", "")
    if not isinstance(name, str) or not name or Path(name).name != name:
        return None, f"invalid library name in {path.name}: {name!r}"
    lib = enabled_dir(m) / name
    if not lib.exists():
        return None, f"library missing: {lib}"
    if lib.is_symlink():
        return None, f"refusing symlinked library {name}"
    if hashlib.sha256(lib.read_bytes()).hexdigest() != record.get("library_sha256"):
        return None, "library changed since enable; enable again"
    return lib, ""
