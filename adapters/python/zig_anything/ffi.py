"""Calls a compiled Zig function through ctypes, following the manifest signature."""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .manifest import Manifest

CTYPES = {
    "u8": ctypes.c_uint8,
    "u16": ctypes.c_uint16,
    "u32": ctypes.c_uint32,
    "u64": ctypes.c_uint64,
    "i8": ctypes.c_int8,
    "i16": ctypes.c_int16,
    "i32": ctypes.c_int32,
    "i64": ctypes.c_int64,
}


def bind(m: Manifest, lib_path: Path) -> Callable[..., Any]:
    lib = ctypes.CDLL(str(lib_path))
    fn = getattr(lib, m.target_symbol)
    argtypes: list[Any] = []
    for t in m.args:
        if t == "bytes":
            argtypes += [ctypes.c_char_p, ctypes.c_size_t]  # ptr, len
        else:
            argtypes.append(CTYPES[t])
    fn.argtypes = argtypes
    fn.restype = CTYPES[m.returns]

    def call(*args: Any) -> Any:
        flat: list[Any] = []
        for t, a in zip(m.args, args, strict=True):
            flat += [a, len(a)] if t == "bytes" else [a]
        return fn(*flat)

    return call
