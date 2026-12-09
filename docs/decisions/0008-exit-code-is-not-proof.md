# 0008. Exit code is not proof; hardening after the security reviews

- Status: accepted
- Date: 2026-12-09

## Context

Automated security reviews of the first two commits found that a port calling
`std.process.exit(0)` at its first long input passed all eight gate checks
(`fixtures/adler32_early_exit.zig`). The replay worker, the leak test and the
cross-arch test all treated exit code 0 as "every case ran". It also found
that an `enable` record could point at a library outside `enabled/` or at a
swapped library, that `migration.id` could contain `../`, that the
`std.heap.` check was a plain substring match, and that an agent could write
its own `enabled/` record.

## Decision

- Python replay: every expected case must return exactly one result. Missing
  cases with exit code 0 count as a crash ("replay ended at case N with exit
  code 0"); unparsable, unknown or repeated lines on stdout count as a crash.
- Generated Zig tests (leak, cross-arch) print
  `zig-anything: completed N of N cases, nonce <nonce>` after the last case;
  the harness requires that exact line, not only exit code 0. The nonce is
  drawn per run and passed in the environment (`ZIG_ANYTHING_NONCE`), so it is
  not in the binary and the compile cache still works.
- `enabled.json` stores `library_sha256`; `@accelerate` refuses a library whose
  hash differs, or whose name is not a plain file name.
- `migration.id` must match `[a-z0-9][a-z0-9_-]{0,63}`.
- A new static check, `no-escape-hatches`, replaces the allocator text check
  from 0005. It tokenizes in one pass (so `"//"` in a string cannot hide the
  code after it), then refuses routes around the harness: allocators outside
  `za`, the process, environment and files (which could forge results or read
  the nonce, including through `std.testing.environ`), writing to stderr
  (any `std.debug` but `assert`: `print` writes where the completion line goes), `asm`, `extern fn`, `@embedFile` (which could read the generated
  test), `@field`, `@cImport`, and imports other than `std`, `za`, `builtin`.
- The agent loop unlinks a symlinked `enabled/` instead of silently failing to
  remove it, and `status` refuses a symlinked or relocated record or library.
- The agent loop also restores `src/za.zig`, and deletes `enabled/` after
  every round.

## Consequences

- Each fix has a test; the early exit has a fixture refused by four checks.
- Not solved: the port runs in the same process as the replay worker and the
  generated tests. The static rules close the obvious routes to forging
  output, but they are textual; hostile native code can find others. The gate stops
  accidents and the shortcuts an agent is likely to take; it is not a sandbox.
  Run agents in a container or with limited permissions.
- Decided: the denylist is not grown further to chase deliberate bypasses.
  Three reviews in a row each found a new route, and a textual denylist
  cannot close them all. New rules are added only for routes an agent is
  likely to take by accident or as a shortcut. Real containment, an
  allowlist checked on Zig's AST or an OS sandbox around the port's
  processes, would be a new decision.
- Not solved: an agent with file access can edit the harness itself. The loop
  restores the files a port could use to cheat directly, not the whole repo.
