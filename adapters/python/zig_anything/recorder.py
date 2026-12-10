"""Behavior Recorder (CONCEPT.md section 8.3).

Generates inputs for a migration unit, runs the Python reference on them, and
writes the results as a JSONL verification corpus that every later gate replays.
"""

from __future__ import annotations

import importlib.util
import json
import random
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .manifest import Manifest

INT_BOUNDS = {
    "u8": (0, 2**8 - 1),
    "u16": (0, 2**16 - 1),
    "u32": (0, 2**32 - 1),
    "u64": (0, 2**64 - 1),
    "i8": (-(2**7), 2**7 - 1),
    "i16": (-(2**15), 2**15 - 1),
    "i32": (-(2**31), 2**31 - 1),
    "i64": (-(2**63), 2**63 - 1),
}


def load_reference(m: Manifest) -> Callable[..., Any]:
    spec = importlib.util.spec_from_file_location(f"_za_ref_{m.id}", m.source_file)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot import {m.source_file}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fn = getattr(module, m.source_symbol)
    # An @accelerate-decorated function may be the Zig port: always record Python.
    return getattr(fn, "__zig_anything_python__", fn)


def edge_values(arg_type: str) -> list[Any]:
    """Hand-picked inputs that random sampling is unlikely to hit."""
    if arg_type == "bytes":
        return [
            b"",
            b"\x00",
            b"\xff",
            b"Wikipedia",  # published Adler-32 test vector: 0x11E60398
            b"\xff" * 5552,  # zlib NMAX: largest run with no u32 overflow
            b"\xff" * 5553,  # one past NMAX
            b"\xff" * (5552 * 3 + 7),
        ]
    lo, hi = INT_BOUNDS[arg_type]
    return sorted({lo, hi, 0 if lo <= 0 <= hi else lo, lo + 1, hi - 1})


def random_value(arg_type: str, rng: random.Random) -> Any:
    if arg_type == "bytes":
        n = rng.choice([rng.randint(0, 64), rng.randint(0, 4096), rng.randint(0, 40_000)])
        return rng.randbytes(n)
    lo, hi = INT_BOUNDS[arg_type]
    return rng.randint(lo, hi)


def generate_inputs(
    m: Manifest, *, seed: int | None = None, count: int | None = None, edges: bool = True
) -> Iterator[list[Any]]:
    # Edge values first, one argument at a time, then seeded random cases.
    if edges:
        for i, t in enumerate(m.args):
            for v in edge_values(t):
                yield [v if j == i else edge_values(tj)[0] for j, tj in enumerate(m.args)]
    rng = random.Random(m.seed if seed is None else seed)
    for _ in range(m.cases if count is None else count):
        yield [random_value(t, rng) for t in m.args]


def encode(value: Any) -> Any:
    return {"hex": value.hex()} if isinstance(value, bytes) else value


def decode(value: Any) -> Any:
    return bytes.fromhex(value["hex"]) if isinstance(value, dict) else value


def record(m: Manifest, out: Path | None = None, inputs: Iterator[list[Any]] | None = None) -> Path:
    """Record the reference on `inputs` (default: the manifest's corpus) into `out`."""
    fn = load_reference(m)
    out = out or m.recorded_cases
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        for n, args in enumerate(inputs if inputs is not None else generate_inputs(m)):
            case: dict[str, Any] = {"case": n, "args": [encode(a) for a in args]}
            try:
                case["result"] = encode(fn(*args))
            except Exception as e:  # noqa: BLE001 - any reference error is recorded, by type
                case["error"] = type(e).__name__
            f.write(json.dumps(case) + "\n")
    return out


def read_cases(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]
