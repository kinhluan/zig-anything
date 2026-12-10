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
    # A bytes return is an owned buffer. `za_free` releases that exact slice
    # through the same `za.allocator` the port allocated it with.
    free = None
    if m.returns == "bytes":
        argtypes += [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_size_t)]
        fn.restype = None
        free = lib.za_free
        free.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        free.restype = None
    else:
        fn.restype = CTYPES[m.returns]
    fn.argtypes = argtypes

    def call(*args: Any) -> Any:
        flat: list[Any] = []
        for t, a in zip(m.args, args, strict=True):
            flat += [a, len(a)] if t == "bytes" else [a]
        if free is None:
            return fn(*flat)
        out_ptr = ctypes.c_void_p()
        out_len = ctypes.c_size_t(0)
        fn(*flat, ctypes.byref(out_ptr), ctypes.byref(out_len))
        n = out_len.value
        if not n:
            return b""
        # Copy before freeing: the pointer is only valid until `za_free`.
        data = ctypes.string_at(out_ptr.value, n)
        free(out_ptr, n)
        return data

    return call
