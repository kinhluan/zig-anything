# 0007. `enable` / `disable` and the `@accelerate` decorator

- Status: accepted
- Date: 2026-12-09

## Context

A gated port is useless until Python code calls it, and the doc requires a
rollback path. Changing call sites (`from checksum_zig import adler32`) makes
rollback a code change, and nothing would stop a stale or never-gated library
from being loaded.

## Decision

- The Python function keeps its body and gets `@accelerate`. The body is the
  reference, the fallback, and what `record` runs (`load_reference` unwraps
  the decorator).
- `enable` refuses unless the last gate passed for the current fingerprint;
  it builds `ReleaseFast` once and writes `enabled/enabled.json` with that
  fingerprint plus `reference_sha256`, a hash of the reference function's
  syntax tree without decorators, so comments, formatting and adding
  `@accelerate` do not count as a change, and edits to the code do.
- At import, `@accelerate` loads the library only if the record still matches;
  otherwise Python runs and `fn.zig_anything_status` gives the reason.
  Loading errors also fall back to Python, with a warning.
- Per call, arguments outside the verified contract (wrong type, `bool`,
  integer out of range, keyword arguments) go to Python, because `ctypes`
  would silently truncate them.
- Rollback: `disable` deletes `enabled/`; `ZIG_ANYTHING_DISABLE=1` forces
  Python for every function without touching files.

## Consequences

- Switching is per machine: the library lives in the git-ignored evidence
  folder. Shipping a port (a wheel, a vendored library) is not solved yet.
- The decision is made at import time: enabling or disabling affects
  processes started afterwards.
- Inputs on which the reference raises are not part of the verified contract
  (the verifier skips them), so in-contract calls that would raise in Python
  may return a value from Zig instead.
- The fingerprint check at import costs one file hash, one AST parse and one
  JSON read per decorated function.
