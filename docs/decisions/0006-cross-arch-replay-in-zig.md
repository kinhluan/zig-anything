# 0006. Cross-architecture replay as a generated Zig test

- Status: accepted
- Date: 2026-12-09

## Context

A port can be right on the developer's machine and wrong elsewhere: a
constant that does not fit a 32-bit `usize`, code behind
`builtin.cpu.arch`, SIMD or intrinsics with different semantics. The doc's
gate 6 asks for verification on every target architecture. Python replay
through `ctypes` cannot load a library built for another CPU, and a target
device may not have Python at all.

## Decision

- Reuse the leak check's approach (0005): the harness writes the corpus,
  now with expected results, to `xarch/cases.bin` and generates
  `xarch/replay_test.zig`, which calls the port on every case and fails on
  any mismatch. One self-contained binary per target, no Python needed.
- Every target in `verification.targets` must compile. Each binary runs
  through the first available runner: the host directly, Rosetta for x86_64
  macOS on Apple Silicon, `qemu-<cpu>` user mode, or Docker with
  `--platform linux/<cpu>` and a `busybox` image (the binaries are static).
- A target that compiled but could not run is reported as "compiled only",
  never as passing. `require_run = true` turns it into a failure, for CI
  machines that have QEMU.
- Default targets: the host, x86_64 macOS, and x86_64, aarch64, riscv64 and
  32-bit x86 Linux. 32-bit x86 is there for `usize` assumptions.
- Binaries are built with `-femit-bin`, which bypasses Zig's cache, so the
  harness keeps its own key (hash of the command and every input) and builds
  targets in parallel.

## Consequences

- `fixtures/adler32_64bit_only.zig` passes every other check and fails
  `cross-arch` because it does not compile for `x86-linux`.
  `fixtures/adler32_x86_64_only_bug.zig` fails through Rosetta on Apple
  Silicon (the test is skipped elsewhere).
- A first gate run is about 30 seconds slower; later runs reuse binaries.
- On a Mac without Docker, Linux targets are compile-only: compiling still
  catches type-width bugs, not runtime ones.
- Replay runs in `ReleaseSafe` only; `ReleaseFast` differences across
  architectures are not checked yet.
- No big-endian target in the default list; add one to `targets` to check it
  (it needs QEMU or Docker to run).
