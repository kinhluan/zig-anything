# AGENTS.md

Instructions for coding agents working in this repository.

## What this repo is

A harness that accepts a Zig port of a Python function only when the port
reproduces the Python function's recorded behavior. The Python function is the
reference. Your job when migrating is to write the Zig side; the harness
decides whether it is correct.

## Setup and commands

```bash
uv sync                                  # Python deps + pinned Zig 0.17.1
uv run zig-anything bridge <file.py> <function> [--returns u32]   # manifest + Zig stub
uv run zig-anything gate <unit-dir>      # definition of done
uv run zig-anything go <unit-dir>        # record -> gate -> bench
uv run zig-anything go <unit-dir> --agent "<cmd>" --rounds 3   # agent writes the port
uv run zig-anything verify <unit-dir>    # build + replay only
uv run zig-anything enable|disable|status <unit-dir>   # switch @accelerate callers
uv run pytest -q                         # tests of the harness itself (parallel)
uv run python -m ziglang build test      # tests of the Zig core
uv run ruff format . && uv run ruff check --fix .   # Python style
```

Never call a system `zig`; the harness uses `python -m ziglang`
(docs/decisions/0002-pin-zig-via-ziglang.md).

## Adding a migration unit

1. Create `examples/<name>/` with the Python reference, e.g. `<name>.py`,
   with type hints (`bytes`, `int`).
2. Run `uv run zig-anything bridge examples/<name>/<name>.py <function>`.
   It writes `zig-anything.toml` and a Zig stub. Python `int` becomes `i64`;
   narrow it with `--args`/`--returns` when the real range is known
   (docs/specifications/manifest.md).
3. Replace the stub body with the port. Keep the generated signature. If the
   port allocates, use `za.allocator` from `@import("za")`. Free every
   allocation before returning, except a `bytes` result: store that exact
   slice in `out_ptr` and `out_len` and do not free it. Length 0 allocates
   nothing. Import only `std`, `za` and `builtin`, and
   do not touch the process, environment, files, `asm` or `extern fn`
   (`no-escape-hatches`).
4. Run `uv run zig-anything go examples/<name>`.
5. On FAIL, read `.zig-anything/<id>/verification/gate.json` for the failing
   check, `counterexamples.jsonl` for mismatches, and the `detail` of any
   crashed mode in `report.json`. Fix the port, rerun.

## Rules

- Do not edit the Python reference or the recorded corpus to make a port pass.
  If you believe the reference is wrong, stop and say so.
- Do not lower `verification.cases`, drop a build mode, or remove edge cases
  to make a port pass.
- A port must pass in every build mode. Passing in `ReleaseFast` but crashing
  in `ReleaseSafe` means it relies on undefined behavior: fix the code, do not
  remove `ReleaseSafe`.
- Do not report speedups unless verification passed; `bench` refuses to run
  otherwise, and after any edit to the port until you verify again.
- Do not set `require_zero_mismatches = false` to make a port pass.
- Do not remove a target from `verification.targets` because the port fails
  there. A port that only works on 64-bit or on one CPU is a failed port.
- Do not run `enable` for the user, or edit `enabled/enabled.json`: switching
  callers to Zig is their decision.
- Do not write recorded results into the port, special-case recorded inputs,
  or build lookup tables from the corpus. `gate` checks for this, and doing it
  is a failed port even if it slips past the checks.

## Definition of done

- `uv run zig-anything gate <unit>` prints `result: PASS`.
- `uv run pytest -q` passes.
- When changing the harness, the mutants in `fixtures/` must still be
  rejected; add a mutant and a test for any new kind of fault you handle.

## Where things are

| Path | Contents |
| --- | --- |
| `adapters/python/zig_anything/` | Harness: `manifest`, `bridge`, `recorder`, `toolchain`, `ffi`, `verifier`, `_replay`, `gate`, `zigtest`, `leak`, `xarch`, `agent`, `bench`, `integrate`, `runtime`, `cli` |
| `src/za.zig`, `build.zig` | Zig core: runtime module ports import as `za`; `zig build test` |
| `examples/` | Migration units |
| `fixtures/` | Broken ports the verifier must reject |
| `tests/` | Harness tests |
| `docs/specifications/` | Manifest and evidence formats |
| `docs/decisions/` | Architecture decision records |
