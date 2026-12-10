# Verification and evidence

Status: implemented in `adapters/python/zig_anything/` (`recorder.py`,
`verifier.py`, `gate.py`, `bench.py`). Levels V0 and V2 of CONCEPT.md
section 8.6, plus the `gate` checks that make a unit done.

## Pipeline

```text
record  -> behavior/recorded-cases.jsonl        (Python reference)
verify  -> for each build mode:
             V0  zig build-lib -dynamic -O <mode>
             V2  replay every case in a child process, compare with Python
           -> verification/report.json, counterexamples.jsonl
gate    -> verify + the checks below            -> verification/gate.json
bench   -> benchmarks/report.json               (latency, Python vs each mode)
```

`zig-anything go <unit>` runs record, gate and bench, and stops before `bench`
when the gate fails. `bench` refuses to run (exit code 1) unless the last
`report.json` passed and its `inputs` fingerprint still matches: the SHA-256 of
the Zig target, the SHA-256 of the recorded corpus, and the build modes. Edit
the port or re-record, and you must verify again before benchmarking.

## Levels

| Level | Check | Pass |
| --- | --- | --- |
| V0 | The Zig target compiles in every configured build mode | `zig build-lib` exits 0 |
| V2 | Every recorded case gives the same result as the Python reference | zero mismatches and no crash, in every mode |

A unit **passes** when every mode compiles, does not crash and, unless the
manifest sets `require_zero_mismatches = false`, has zero mismatches. With that
set to `false`, `passed` can be true while `levels.V2_recorded_replay` is false.

Verifying the same port in `ReleaseSafe` and `ReleaseFast` doubles as a check
for undefined behavior. A port that traps in `ReleaseSafe` and silently returns
wrong values in `ReleaseFast` is relying on overflow or similar behavior.

## Gate: the definition of done

`verify` asks whether the port matches the recording. `gate` also asks whether
the port is a real implementation, which matters once an agent writes it: the
cheapest way to match a recording is to memorise it. A unit is done only when
`zig-anything gate <unit>` passes all nine checks:

| Check | Fails when |
| --- | --- |
| `not-a-stub` | The `@panic("zig-anything: not ported yet")` stub from `bridge` is still in the port |
| `zig-fmt` | `zig fmt --check` would reformat the port |
| `no-escape-hatches` | After removing comments and blanking string and char literals in one pass, and joining member access split by whitespace (`std\n    .heap` is `std.heap`), the port accesses `.heap`, `.c_allocator`, `.raw_c_allocator`, `.malloc`, `.calloc`, `.realloc`, `.mmap`, `.posix`, `.process`, `.fs`, `.io`, `.Io`, `.Thread`, `.testing`, `.environ`, `.getenv`, `.exit`, `.abort`, `.log`, `.start`, `std.c`, `.os` (except `.os.tag`), or uses `.debug` for anything but `.debug.assert` (stderr carries the completion line); uses `asm`, `extern fn`, `@cImport`, `@cInclude`, `@embedFile`, `@field`, `@extern`, `@export` or `@syscall`; or imports anything but `std`, `za` and `builtin` |
| `zig-test` | `zig test` on the port fails (Debug build, every safety check on; runs the port's own `test` blocks) |
| `recorded-replay` | `verify` fails (same rules as above, including `require_zero_mismatches`) |
| `fresh-cases` | The port differs from Python on inputs that were never recorded: `max(100, cases / 2)` random cases from seed `seed + 1000003`, in every build mode. Always exact, whatever `require_zero_mismatches` says |
| `no-leaks` | Replaying the recorded corpus under `std.testing.allocator` leaves an allocation unfreed, or the slice freed for a `bytes` return is not the slice the port allocated (allocators outside `za` are refused by `no-escape-hatches`) |
| `no-pasted-answers` | An integer literal in the port equals a recorded result, is above 65535, and does not appear as a literal in the Python reference. Or a whole string literal is a recorded `bytes` result of at least 4 bytes, or that result's hex text, and the reference has neither |
| `cross-arch` | The port does not compile for one of `verification.targets`, or a target this host can run replays any recorded case differently. With `require_run = true`, a target that only compiled also fails |

`fresh-cases` catches a port that learned the corpus (a lookup table passes
`recorded-replay` perfectly and fails here). `no-pasted-answers` catches a
single pasted answer that fresh random inputs are unlikely to hit. Neither is
a proof; see docs/decisions/0004-gate-anti-memorisation.md for the trade-offs.

`no-leaks` is the doc's gate 4 and the first check written in Zig: the
harness generates `leak/leak_test.zig` and `leak/cases.bin`, and `zig test`
reports each unfreed allocation with the port line that made it
(docs/decisions/0005-leak-check-in-zig.md).

`cross-arch` is the doc's gate 6. The harness writes `xarch/cases.bin` with
the expected results and a generated `xarch/replay_test.zig`, cross-compiles
it (`zig test -target <t> -O ReleaseSafe --test-no-exec`) and runs each
binary with the first runner that applies: directly for the host, `arch
-x86_64` (Rosetta) for x86_64 macOS on Apple Silicon, `qemu-<cpu>` on PATH or
`docker run --platform linux/<cpu>` for Linux. Binaries are rebuilt only when
a hash of the command, port, `za.zig`, test and cases changes
(docs/decisions/0006-cross-arch-replay-in-zig.md).

## Integration: `enable`, `disable`, `@accelerate`

`enable` refuses unless `verification/gate.json` passed and its `inputs`
equal the current fingerprint (port, recorded cases, build modes). It builds
`ReleaseFast` and writes `enabled/` with the library and `enabled.json`,
whose `inputs` add `reference_sha256`: a hash of the reference function's
syntax tree without decorators.

`@accelerate` checks, at import, that `enabled.json` exists and its `inputs`
still match. Then each call goes to Zig only if the arguments are in the
contract (`bytes` is `bytes`; an integer is an `int`, not a `bool`, within
the type's range); anything else, and keyword arguments, go to Python.
`ZIG_ANYTHING_DISABLE=1` forces Python. `recorder.load_reference` always
returns the undecorated Python function, so recording and benchmarking never
measure the port against itself (docs/decisions/0007-enable-and-accelerate.md).

## Recording

Cases come in two parts:

1. **Edge cases**, from `edge_values()` in `recorder.py`, one argument at a
   time. For `bytes`: empty, one zero byte, one `0xff`, a known test vector,
   and long runs of `0xff` around 5552 bytes. For integers: minimum, maximum,
   zero, and their neighbours.
2. **Random cases**, `verification.cases` of them, from `verification.seed`.
   Random `bytes` lengths are drawn from 0–64, 0–4,096 or 0–40,000.

`record` (and `go`) always rewrites the corpus. `verify` records only when no
corpus exists yet.

## Completeness

Exit code 0 is not proof that every case ran. Python replay requires exactly
one result per expected case; generated Zig tests must print
`zig-anything: completed N of N cases, nonce <nonce>`, where the nonce is
drawn per run and passed in `ZIG_ANYTHING_NONCE`, so a port cannot print the
line ahead of time. Anything less fails the check
(docs/decisions/0008-exit-code-is-not-proof.md).

## Crash isolation

Native code runs in a child process (`python -m zig_anything._replay`) that
prints one result per case and flushes after each. If it dies:

- the mode is marked `crashed`;
- `crash_case` is the first expected case with no result;
- `detail` is the first stderr line containing `panic:` (Zig's safety-check
  message), else the last stderr line.

## Evidence layout

Written next to the manifest, under `.zig-anything/<id>/` (git-ignored):

```text
.zig-anything/<id>/
├── behavior/
│   ├── recorded-cases.jsonl
│   └── gate-fresh-cases.jsonl     (written by gate)
├── verification/
│   ├── report.json
│   ├── counterexamples.jsonl
│   └── gate.json
├── leak/                          (written by gate)
│   ├── leak_test.zig
│   ├── cases.bin
│   └── leak_test.log
├── benchmarks/report.json
├── artifacts/<mode>/lib<id>.dylib   (.so on Linux, .dll on Windows)
└── zig-cache/
```

## File formats

`recorded-cases.jsonl`, one case per line. `bytes` values are hex-encoded:

```json
{"case": 3, "args": [{"hex": "57696b697065646961"}], "result": 300286872}
{"case": 4, "args": [{"hex": "41"}], "result": {"hex": "3431"}}
{"case": 9, "args": [42], "error": "ValueError"}
```

A `bytes` result is hex, same as a `bytes` argument. The generated leak test
and cross-arch replay free that slice before the next case. Python replay
copies it, then calls `za_free`.

`report.json`:

```json
{
  "migration": "adler32",
  "levels": {"V0_compilation": true, "V2_recorded_replay": false},
  "require_zero_mismatches": true,
  "cases_recorded": 307,
  "cases_skipped_reference_error": 0,
  "modes": [
    {"mode": "ReleaseSafe", "compiled": true, "replayed": 6, "mismatches": 0,
     "crashed": true, "crash_case": 6, "detail": "thread 7568389 panic: integer overflow",
     "passed": false}
  ],
  "passed": false,
  "inputs": {"target_sha256": "9f2c...", "cases_sha256": "41ab...",
             "build_modes": ["ReleaseSafe", "ReleaseFast"]}
}
```

`counterexamples.jsonl`, one mismatch per line:

```json
{"mode": "ReleaseFast", "case": 6, "args": [{"hex": "ffff..."}], "expected": 3923648177, "actual": 1234}
```

`benchmarks/report.json` gives, for `python` and each `zig-<mode>`: total
`seconds` (best of 5 passes over the corpus), `us_per_call`, and
`speedup_vs_python`, plus the Python version, machine and OS.

## Reading benchmark numbers

Each call to Zig goes through `ctypes`, which costs a few microseconds. On
short inputs that overhead dominates, so the speedup understates the Zig code
itself. Compare on large inputs before drawing conclusions.

## Not yet implemented

V3–V7 (property-based, fuzz, symbolic, formal) and hardware budgets
(including a performance floor). Cross-arch replay runs where this host
can (native, Rosetta, QEMU or Docker) and is compile-only otherwise.
