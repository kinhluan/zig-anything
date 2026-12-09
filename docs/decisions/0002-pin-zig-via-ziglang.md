# 0002. Pin the Zig compiler through the `ziglang` package

- Status: accepted
- Date: 2026-12-09

## Context

Zig is pre-1.0 and breaks source compatibility between releases. A port that
compiles on one version may not compile on the next, which would show up as a
V0 failure unrelated to the port's correctness. A system-wide `zig` differs
from machine to machine.

## Decision

The compiler is a dev dependency, `ziglang==0.17.1`, pinned exactly in
`pyproject.toml` and locked in `uv.lock`. The harness always invokes it as
`python -m ziglang`, never a `zig` on `PATH`.

## Consequences

- `uv sync` is the only setup step; no system install needed.
- Every developer and CI run uses the same compiler.
- Upgrading Zig is an explicit change to `pyproject.toml`, after which every
  unit must be re-verified.
- A system `zig` (for editors, ZLS or experiments) may be any version; it does
  not affect verification.
