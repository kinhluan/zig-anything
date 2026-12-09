"""`@accelerate`: call the enabled Zig port in place of a Python function.

    from zig_anything import accelerate

    @accelerate
    def adler32(data: bytes) -> int: ...

At import, the decorator finds the function's `zig-anything.toml` (next to
its file, or the path given), and swaps in the Zig port only if it is enabled
and still matches what was gated. Otherwise the Python function runs, and the
reason is in `adler32.zig_anything_status`.

Calls are checked against the manifest signature first. An argument the port
was never verified for (wrong type, integer out of range) goes to Python
instead of being truncated by the C ABI.

`ZIG_ANYTHING_DISABLE=1` forces Python everywhere, without touching any file.
"""

from __future__ import annotations

import functools
import inspect
import os
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any, overload

from . import ffi, integrate, manifest, recorder


def _find_manifest(fn: Callable[..., Any], where: str | Path | None) -> manifest.Manifest:
    here = Path(inspect.getfile(fn)).resolve().parent
    if where is not None:
        p = Path(where)
        return manifest.load(p if p.is_absolute() else here / p)
    m = manifest.load(here)
    if m.source_symbol != fn.__name__:
        raise LookupError(
            f"{here}/zig-anything.toml migrates {m.source_symbol!r}, not {fn.__name__!r}"
        )
    return m


def in_contract(m: manifest.Manifest, args: tuple[Any, ...]) -> bool:
    """True when every argument is one the port was verified for."""
    if len(args) != len(m.args):
        return False
    for t, a in zip(m.args, args, strict=True):
        if t == "bytes":
            if not isinstance(a, bytes):
                return False
        else:
            lo, hi = recorder.INT_BOUNDS[t]
            if type(a) is not int or not lo <= a <= hi:
                return False
    return True


def _accelerate[F: Callable[..., Any]](fn: F, where: str | Path | None) -> F:
    def python_only(reason: str) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            return fn(*args, **kwargs)

        wrapper.zig_anything_status = f"python: {reason}"  # type: ignore[attr-defined]
        wrapper.__zig_anything_python__ = fn  # type: ignore[attr-defined]
        return wrapper  # type: ignore[return-value]

    if os.environ.get("ZIG_ANYTHING_DISABLE") == "1":
        return python_only("ZIG_ANYTHING_DISABLE=1")
    try:
        m = _find_manifest(fn, where)
        lib, reason = integrate.status(m)
        if lib is None:
            return python_only(reason)
        port = ffi.bind(m, lib)
    except Exception as e:  # noqa: BLE001 - any failure to load means: run Python
        warnings.warn(f"zig-anything: {fn.__name__} runs in Python: {e}", stacklevel=3)
        return python_only(str(e))

    @functools.wraps(fn)
    def accelerated(*args: Any, **kwargs: Any) -> Any:
        if kwargs or not in_contract(m, args):
            return fn(*args, **kwargs)
        return port(*args)

    accelerated.zig_anything_status = f"zig: {lib.name}"  # type: ignore[attr-defined]
    accelerated.__zig_anything_python__ = fn  # type: ignore[attr-defined]
    return accelerated  # type: ignore[return-value]


@overload
def accelerate[F: Callable[..., Any]](fn: F) -> F: ...
@overload
def accelerate[F: Callable[..., Any]](
    fn: None = None, *, manifest: str | Path | None = None
) -> Callable[[F], F]: ...


def accelerate(fn: Any = None, *, manifest: str | Path | None = None) -> Any:
    """Decorator; use bare (`@accelerate`) or with a manifest path."""
    if fn is not None:
        return _accelerate(fn, manifest)
    return lambda f: _accelerate(f, manifest)
