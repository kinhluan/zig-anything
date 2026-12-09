"""Compiles a Zig migration target into a shared library through the C ABI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .manifest import Manifest

# The Zig core's runtime module, imported by ports as `@import("za")`.
# Resolved from the repository checkout (adapters/python/zig_anything -> repo).
ZA_SOURCE = Path(__file__).resolve().parents[3] / "src" / "za.zig"


def lib_name(stem: str) -> str:
    if sys.platform == "darwin":
        return f"lib{stem}.dylib"
    if sys.platform == "win32":
        return f"{stem}.dll"
    return f"lib{stem}.so"


def zig_cmd() -> list[str]:
    # The ziglang wheel pins the compiler per project; no system install needed.
    return [sys.executable, "-m", "ziglang"]


class BuildError(RuntimeError):
    pass


def za_source() -> Path:
    if not ZA_SOURCE.exists():
        raise BuildError(
            f"Zig runtime module not found at {ZA_SOURCE}; "
            "zig-anything must run from a repository checkout for now"
        )
    return ZA_SOURCE


def port_module_flags(m: Manifest, name: str = "root") -> list[str]:
    """CLI flags declaring the port as module `name`, with `za` available to it.

    Zig's syntax: a module's `--dep` flags come right before its `-M`.
    """
    return ["--dep", "za", f"-M{name}={m.target_file}", f"-Mza={za_source()}"]


def build(m: Manifest, mode: str) -> Path:
    out_dir = m.evidence_dir / "artifacts" / mode
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / lib_name(m.id)
    cmd = [
        *zig_cmd(),
        "build-lib",
        "-dynamic",
        "-O",
        mode,
        *port_module_flags(m),
        f"-femit-bin={out}",
        "--cache-dir",
        str(m.evidence_dir / "zig-cache"),
    ]
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise BuildError(f"zig build-lib failed for {mode}:\n{proc.stderr}")
    return out
