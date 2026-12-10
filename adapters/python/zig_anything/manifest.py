"""Migration manifest (CONCEPT.md section 11): the contract for one migration unit."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Types a migration unit may use in its signature, for the MVP.
# A "bytes" argument crosses the C ABI as a pointer and a length.
# A "bytes" return adds out_ptr and out_len, and the export returns void:
# the port allocates that exact slice with za.allocator and the caller frees it.
INT_TYPES = {"u8", "u16", "u32", "u64", "i8", "i16", "i32", "i64"}
ARG_TYPES = INT_TYPES | {"bytes"}
RETURN_TYPES = INT_TYPES | {"bytes"}


def zig_params(
    args: list[str], returns: str, names: list[str] | None = None
) -> tuple[str, str, list[str]]:
    """C ABI parameter list, Zig return type, and names a stub must discard.

    Parameter names may differ between call sites. Types and order may not.
    """
    labels = names if names is not None else [f"a{i}" for i in range(len(args))]
    params: list[str] = []
    discards: list[str] = []
    for name, arg_type in zip(labels, args, strict=True):
        if arg_type == "bytes":
            params += [f"{name}_ptr: [*]const u8", f"{name}_len: usize"]
            discards += [f"{name}_ptr", f"{name}_len"]
        else:
            params.append(f"{name}: {arg_type}")
            discards.append(name)
    if returns == "bytes":
        params += ["out_ptr: *[*]u8", "out_len: *usize"]
        discards += ["out_ptr", "out_len"]
        zig_return = "void"
    else:
        zig_return = returns
    return ", ".join(params), zig_return, discards


# The host, plus 64-bit x86/ARM/RISC-V Linux and 32-bit x86 (catches usize assumptions).
# The id names the evidence folder and the library: no path separators or "..".
ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")

DEFAULT_TARGETS = [
    "native",
    "x86_64-macos",
    "x86_64-linux",
    "aarch64-linux",
    "riscv64-linux",
    "x86-linux",
]


@dataclass(frozen=True)
class Manifest:
    path: Path
    id: str
    source_file: Path
    source_symbol: str
    target_file: Path
    target_symbol: str
    args: list[str]
    returns: str
    build_modes: list[str] = field(default_factory=lambda: ["ReleaseSafe", "ReleaseFast"])
    cases: int = 500
    seed: int = 0
    require_zero_mismatches: bool = True
    # Cross-architecture check: Zig targets ("native", "aarch64-linux", ...).
    targets: list[str] = field(default_factory=lambda: list(DEFAULT_TARGETS))
    # Fail when a target compiles but this host has no way to run it.
    require_run: bool = False

    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def evidence_dir(self) -> Path:
        """Evidence layout from CONCEPT.md section 12, one folder per unit."""
        return self.root / ".zig-anything" / self.id

    @property
    def recorded_cases(self) -> Path:
        return self.evidence_dir / "behavior" / "recorded-cases.jsonl"


def load(path: str | Path) -> Manifest:
    path = Path(path).resolve()
    if path.is_dir():
        path = path / "zig-anything.toml"
    data = tomllib.loads(path.read_text())

    unit_id = data["migration"]["id"]
    if not isinstance(unit_id, str) or not ID_PATTERN.fullmatch(unit_id):
        raise ValueError(f"{path}: migration.id must match {ID_PATTERN.pattern}, got {unit_id!r}")

    sig = data["signature"]
    for t in sig["args"]:
        if t not in ARG_TYPES:
            raise ValueError(f"{path}: unsupported argument type {t!r}")
    if sig["returns"] not in RETURN_TYPES:
        raise ValueError(f"{path}: unsupported return type {sig['returns']!r}")

    ver = data.get("verification", {})
    return Manifest(
        path=path,
        id=data["migration"]["id"],
        source_file=path.parent / data["source"]["file"],
        source_symbol=data["source"]["symbol"],
        target_file=path.parent / data["target"]["file"],
        target_symbol=data["target"]["symbol"],
        args=list(sig["args"]),
        returns=sig["returns"],
        build_modes=list(ver.get("build_modes", ["ReleaseSafe", "ReleaseFast"])),
        cases=int(ver.get("cases", 500)),
        seed=int(ver.get("seed", 0)),
        require_zero_mismatches=bool(ver.get("require_zero_mismatches", True)),
        targets=list(ver.get("targets", DEFAULT_TARGETS)),
        require_run=bool(ver.get("require_run", False)),
    )
