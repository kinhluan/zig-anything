# 0005. Check leaks in Zig, through a swappable `za.allocator`

- Status: accepted; amended by 0008 and 0009
- Date: 2026-12-09

## Context

A port can return the right value for every case and still leak memory on
every call. Python replay through `ctypes` cannot see Zig allocations. Zig's
`std.testing.allocator` reports every allocation not freed by the end of a
test, with the line that made it, but only for allocations that go through it.

## Decision

- The Zig core gets its first module, `src/za.zig`, with
  `pub var allocator: std.mem.Allocator = std.heap.page_allocator`. Ports that
  allocate import it as `@import("za")` and allocate only through it. The
  harness passes the module to every compilation (`--dep za -Mza=src/za.zig`).
- `gate` generates `leak_test.zig` per unit: it sets
  `za.allocator = std.testing.allocator`, decodes the recorded arguments from
  `cases.bin` (embedded with `@embedFile`), and calls the port once per case.
  For a `bytes` return it then frees the slice the port stored in `out_ptr`
  and `out_len` (0009). That slice is the one allocation the port must not free.
- The test reaches the port's C-ABI symbol through an `extern fn` declaration
  plus `comptime { _ = port; }`, so ports keep a plain `export fn` and need no
  `pub`.
- A port that reaches memory outside `za` is refused outright: allocations
  made there are invisible to the check. Amended after review: the check
  removes comments and strings, then looks for member access to `.heap`,
  `.c_allocator`, `.raw_c_allocator`, `.malloc`, `.calloc`, `.realloc`,
  `.mmap` or `.posix` (so `const s = std; s.heap` is caught) and for any
  `extern fn`. A local variable named `heap` is allowed.
- `build.zig` and `build.zig.zon` (`minimum_zig_version = "0.17.1"`) exist from
  now on; `zig build test` runs the core's own tests.

## Consequences

- A leaking port that matches every case fails `no-leaks` with, for example,
  "307 allocation(s) not freed; first allocated at checksum.zig:9:35".
- Ports that do not allocate pass trivially.
- The allocator check is textual: it refuses a port that only mentions those
  names in code that never runs, and it cannot see every route to memory.
  It is a guard against the obvious paths, not a proof.
- `za.zig` is found relative to the repository checkout, so the harness does
  not yet work as an installed package outside the repository.
