# Architecture

How the pieces of zig-anything fit together. The
[specifications](specifications/) define the contracts, and the
[decision records](decisions/) explain why each choice was made. This page is
the map between them.

## Modules

The harness is the Python package in `adapters/python/zig_anything/`. The
only Zig it ships is `src/za.zig`, the `za` module that ports import.

```mermaid
flowchart TD
    cli["cli"] --> bridge
    cli --> recorder
    cli --> verifier
    cli --> gate
    cli --> bench
    cli --> integrate
    cli --> agent

    agent -->|each round| gate
    gate --> recorder
    gate --> verifier
    gate --> leak
    gate --> xarch
    leak --> zigtest
    xarch --> zigtest
    verifier -->|child process| replay["_replay"]
    replay --> ffi
    bench --> ffi
    runtime["runtime<br/>(@accelerate)"] --> integrate
    runtime --> ffi

    manifest["manifest"] -.->|read by all| cli
    toolchain["toolchain"] -.->|builds for| verifier
```

| Module | Role |
| --- | --- |
| `manifest` | Loads and validates `zig-anything.toml`, the contract for one migration unit |
| `bridge` | Reads the Python type hints with `ast` and writes the manifest and a Zig stub |
| `recorder` | Imports the Python reference, generates edge and seeded random inputs, saves results as JSONL |
| `toolchain` | Runs the pinned `ziglang` compiler; builds the port as a shared library per mode |
| `ffi` | Binds the built library with `ctypes`, following the manifest signature |
| `verifier` | Builds each mode and replays the corpus in a child process (`_replay`); writes the fingerprint of what was verified |
| `zigtest` | Generates the `zig test` files that replay the corpus in Zig, without Python |
| `leak` | Runs the generated test with `std.testing.allocator` as `za.allocator` |
| `xarch` | Builds the generated test for each target and runs it natively, under Rosetta, QEMU or Docker |
| `gate` | The nine checks, in order; writes `gate.json` |
| `bench` | Times Python against each build; refused unless verification passed for the current port |
| `integrate` | `enable`, `disable`, `status`: copies a gated library aside and records what was gated |
| `runtime` | `@accelerate`: calls the enabled port when its record still matches, Python otherwise |
| `agent` | Hands the port to a coding agent, gates each round, feeds failures back, restores protected files |

## Flow of one unit

1. `bridge` writes the manifest and the stub. Nothing is imported.
2. `record` imports the reference and saves its results. This corpus is the
   specification the port must meet.
3. The port is written, by hand or by `go --agent`.
4. `gate` runs the nine checks, cheapest first: static checks on the source,
   then the Zig tests, recorded and fresh replay, leaks, pasted answers, and
   cross-architecture replay. See [verification](specifications/verification.md).
5. `enable` copies the library only if `gate.json` passed for the current
   fingerprint (port, corpus and build modes), and records it with a hash of
   the reference and of the copied library.
6. At call time, `@accelerate` compares the record with the current inputs
   and the library's hash, and checks each argument against the contract.
   Any mismatch runs Python.

## Processes

Native code never runs in the process that decides the verdict when it can
crash. Where it runs:

| Process | Runs | Why |
| --- | --- | --- |
| Harness (`uv run zig-anything`) | The Python reference, the static checks, the verdict | The reference is trusted user code |
| Replay worker (`python -m zig_anything._replay`) | The port via `ctypes`, in ReleaseSafe and ReleaseFast | A panic or segfault becomes evidence, not a dead harness ([ADR 0003](decisions/0003-replay-in-child-process.md)) |
| `zig test` binary | The port with the leak-checking allocator | Python cannot see Zig allocations ([ADR 0005](decisions/0005-leak-check-in-zig.md)) |
| Cross-arch binary, native or emulated | The port on another CPU | No Python on the target ([ADR 0006](decisions/0006-cross-arch-replay-in-zig.md)) |
| Agent command | Whatever the agent runs | Its report is never trusted; only `gate` decides |
| Caller's process | The enabled port via `@accelerate` | That is the point; rollback is `disable` ([ADR 0007](decisions/0007-enable-and-accelerate.md)) |

## Trust boundaries

- **The reference and the harness are trusted.** The corpus they produce is
  the ground truth.
- **The port is not.** It is checked against the corpus, against fresh
  inputs it has never seen, and against static rules. A test run counts only
  when it prints the completion line with this run's nonce
  ([ADR 0008](decisions/0008-exit-code-is-not-proof.md)).
- **The gate is not a sandbox.** The port runs in the same process as the
  replay worker and the generated tests. The static rules catch accidents and
  likely shortcuts, not hostile native code. Run agents in a container.
- **The agent is not.** After each round the loop restores the reference,
  the manifest and `za.zig`, and deletes `enabled/`, so an agent cannot
  enable its own port.

## On disk

Each unit keeps its evidence in `.zig-anything/<id>/` next to its manifest.
Evidence is what `bench`, `enable` and `status` read; caches can be deleted
at any time and are rebuilt on the next run.

| Path | Kind |
| --- | --- |
| `behavior/`, `verification/`, `benchmarks/` | Evidence |
| `enabled/` | What `@accelerate` loads, and the record of what was gated |
| `agent/` | Prompts, logs and history of each agent round |
| `leak/`, `xarch/`, `artifacts/` | Generated tests and build outputs |
| `zig-cache/` | Zig build cache |
