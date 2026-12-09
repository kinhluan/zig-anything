# 0001. Write the harness in Python first, the Zig core later

- Status: accepted; amended by 0005 (the Zig core starts with the leak check)
- Date: 2026-12-09

## Context

CONCEPT.md places the core (CLI, analyzer, recorder, verifier) in Zig under
`src/`. The MVP migrates Python functions, so the harness has to import Python
modules, run the reference, and call the compiled port. Python's `importlib`
and `ctypes` do all three without a bridge.

## Decision

The MVP harness is a Python package in `adapters/python/zig_anything/`, not in
`src/`. `pyproject.toml` sets `module-root = "adapters/python"` so `src/` stays
free for the Zig core. No `build.zig` exists until there is Zig core code.

## Consequences

- The first end-to-end run worked on day one with standard-library tools only.
- Recording and replay for Python stay in the Python adapter even after a Zig
  core exists; what moves to Zig is orchestration and the source-agnostic parts.
- Until then, the evidence formats in `docs/specifications/` are the contract
  that a Zig core must keep.
