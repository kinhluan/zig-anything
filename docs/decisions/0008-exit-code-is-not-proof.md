# 0008. Exit code is not proof; hardening after the first security review

- Status: accepted
- Date: 2026-12-09

## Context

An automated security review of the first commit found that a port calling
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
  `zig-anything: completed N of N cases` after the last case; the harness
  requires that exact line, not only exit code 0.
- `enabled.json` stores `library_sha256`; `@accelerate` refuses a library whose
  hash differs, or whose name is not a plain file name.
- `migration.id` must match `[a-z0-9][a-z0-9_-]{0,63}`.
- The allocator check is token-based (see 0005).
- The agent loop also restores `src/za.zig`, and deletes `enabled/` after
  every round.

## Consequences

- Each fix has a test; the early exit has a fixture refused by four checks.
- Not solved: the port runs in the same process as the replay worker and the
  generated tests, so deliberately hostile native code can still forge their
  output (write the completion line, or results, itself). The gate stops
  accidents and the shortcuts an agent is likely to take; it is not a sandbox.
  Run agents in a container or with limited permissions.
- Not solved: an agent with file access can edit the harness itself. The loop
  restores the files a port could use to cheat directly, not the whole repo.
