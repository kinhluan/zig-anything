# 0003. Replay native code in a child process

- Status: accepted
- Date: 2026-12-09

## Context

A Zig port loaded with `ctypes` runs inside the caller's process. In
`ReleaseSafe`, a failed safety check (integer overflow, out-of-bounds index)
panics and aborts the process; in any mode a bad pointer can segfault. Run
in-process, one faulty port would kill the harness and leave no report.

## Decision

`verifier.py` runs replay in a child process (`python -m zig_anything._replay`)
that prints one JSON result per case and flushes after each. The parent
compares results and, when the child exits non-zero, records the crash, the
first case without a result, and Zig's `panic:` message.

## Consequences

- A crash becomes evidence: "CRASHED at case 6: panic: integer overflow".
- Each build mode costs one extra Python start-up, under a second.
- `bench.py` calls the port in-process. It refuses to run unless the latest
  verification passed for the current port and corpus, so a crash is not expected there.
