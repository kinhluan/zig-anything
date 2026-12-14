# zig-anything

**Rewrite Python functions in Zig, and prove they still behave the same.**

Speed up a hot Python function by rewriting it in Zig, without trusting the
rewrite blindly. A verification harness for porting Python to Zig. The Python
function is the reference. Its Zig port is accepted only when `gate` passes,
and `gate` is built to refuse ports that merely look right: ones that
memorised the recorded answers, leak memory, rely on undefined behavior, or
only work on one CPU. A coding agent can write the port; the harness decides
whether it is done. Once it is, one decorator switches callers over, and one
command switches them back.

> [!NOTE]
> Early MVP. One source language (Python), pure functions over `bytes` and
> fixed-width integers, two examples. See [Not yet](#not-yet).

## Why

Rewriting a hot Python function in Zig is easy. Knowing the rewrite is right is not:

- **Python and Zig disagree in quiet places.** Python's `int` never overflows;
  Zig's `u32` does. Short tests pass, long inputs break.
- **Native bugs are invisible to Python tests.** Undefined behavior, leaks and
  crashes only show up in the Zig build, and a crash takes the test run down with it.
- **"Works on my machine" is now per CPU.** A port built on an Apple Silicon
  laptop can fail to compile for 32-bit, or compute differently on x86_64.
- **AI-written ports pass tests they should fail.** An agent under pressure can
  hard-code answers or edit the reference until everything is green.
- **Speedups get reported before correctness.** "50x faster" means nothing if
  1% of the answers are wrong.
- **Switching over is a one-way door.** Once call sites import the native
  build, rolling back is a code change, and nothing stops a stale build from
  being loaded.

zig-anything turns the Python function into a recorded contract and checks
the Zig port against it and against inputs it has never seen, in both safety
modes, under a leak-checking allocator, and on other architectures. It
refuses to benchmark or enable anything that has not passed, and falls back
to Python the moment the port, the reference or the cases change.

```mermaid
flowchart LR
    py["Python function<br/>(reference)"] -->|bridge| stub["Zig stub +<br/>manifest"]
    py -->|record| cases[("recorded<br/>cases")]
    stub -->|you or an agent| port["Zig port"]
    port --> gate{"gate<br/>9 checks"}
    cases --> gate
    gate -->|fail: feed back| port
    gate -->|pass| enable["enable"]
    enable --> acc["@accelerate<br/>calls Zig"]
    acc -.->|"port, reference or cases changed,<br/>arg out of contract, or disable"| fallback["Python runs"]
```

## Quick start

```bash
uv sync                                       # Python deps + a pinned Zig 0.17.1 (no system install)
uv run zig-anything go examples/checksum      # record -> gate -> bench (integer result)
uv run zig-anything go examples/hexlify       # same loop: bytes in, bytes out
uv run zig-anything enable examples/checksum  # callers of adler32() now run the Zig build
```

```text
gate adler32:
  PASS  not-a-stub
  PASS  zig-fmt
  PASS  no-escape-hatches
  PASS  zig-test
  PASS  recorded-replay
  PASS  fresh-cases
  PASS  no-leaks
  PASS  no-pasted-answers
  PASS  cross-arch  (ran: native (native), x86_64-macos (rosetta); compiled only: x86_64-linux, aarch64-linux, riscv64-linux, x86-linux (install qemu-user or start Docker to run them))
result: PASS
bench adler32: 307 calls, 1,874,494 bytes
  python                367.689 us/call   x1.0
  zig-ReleaseSafe         7.692 us/call   x47.8
  zig-ReleaseFast         3.181 us/call   x115.6
```

The sample is `examples/checksum` on an Apple Silicon Mac without Docker or
QEMU, so the four Linux targets were compiled but not run. Speedups vary a
lot between runs (x50 to x125 on the same machine) and include the `ctypes`
call overhead; measure on large inputs before drawing conclusions.
`examples/hexlify` calls CPython's `binascii`, so that port is not faster.

## Port a function

```bash
# 1. Manifest + Zig stub from the Python type hints (nothing is imported or run)
uv run zig-anything bridge path/to/mod.py my_function --returns u32

# 2a. Write the port yourself in path/to/mod.zig, then
uv run zig-anything gate path/to/

# 2b. Or let a coding agent write it; gate failures are fed back each round
uv run zig-anything go path/to/ --agent "claude -p --permission-mode acceptEdits" --rounds 3
```

Python `int` maps to `i64` until you narrow it with `--args` / `--returns`.
Each `bytes` argument becomes `ptr: [*]const u8, len: usize`. A `bytes`
return adds `out_ptr: *[*]u8` and `out_len: *usize`, and the Zig function
returns `void`: the port allocates that exact slice with `za.allocator`
and the caller frees it. Any other allocation is freed before returning.

## Use the port

Decorate the Python function, as
[`examples/checksum/checksum.py`](examples/checksum/checksum.py) does.
Nothing else in the calling code changes:

```python
from zig_anything import accelerate


@accelerate
def adler32(data: bytes) -> int:
    # The Python body stays: it is the reference, and the fallback.
    a, b = 1, 0
    for byte in data:
        a = (a + byte) % 65521
        b = (b + a) % 65521
    return (b << 16) | a
```

At import, `@accelerate` calls the Zig build only if `enable` accepted it
and nothing has changed since: not the port, not the recorded cases, not
the Python function's code (comments and formatting do not count).
Otherwise the Python body runs, and `adler32.zig_anything_status` says why.

| To | Run |
| --- | --- |
| Switch to Zig | `zig-anything enable <unit>`: refused unless the last `gate` passed for the current port |
| Roll back | `zig-anything disable <unit>`, or `ZIG_ANYTHING_DISABLE=1` for every function, no files touched |
| See which one runs | `zig-anything status <unit>` |

```text
$ uv run zig-anything status examples/checksum
adler32: zig (libadler32.dylib)
$ echo "// edit" >> examples/checksum/checksum.zig
$ uv run zig-anything status examples/checksum
adler32: python (changed since enable: target_sha256; gate and enable again)
```

The switch is made when the module is imported, so it applies to processes
started afterwards. Arguments the port was never verified for (`str` where it expects `bytes`,
an integer outside `u8`) go to Python instead of being silently truncated
by the C ABI.

## Commands

| Command | What it does |
| --- | --- |
| `bridge <file.py> <function>` | Write `zig-anything.toml` and a Zig stub with the matching C ABI signature |
| `record <unit>` | Run the Python reference on edge cases and seeded random inputs; save the results |
| `verify <unit>` | Build the port in each mode and replay every recorded case in a child process |
| `gate <unit>` | The definition of done: the nine checks below |
| `bench <unit>` | Time Python against each Zig build; refused unless the last verification passed for the current port |
| `go <unit>` | `record`, then `gate`, then `bench` if the gate passed |
| `go <unit> --agent "<cmd>" --rounds N` | Hand the port to an agent, gate each round, feed failures back, stop at the first clean pass |
| `enable` / `disable` / `status <unit>` | Let `@accelerate` call the gated port, roll back, or say which one runs |

`<unit>` is a `zig-anything.toml` or the directory that holds it.

## What `gate` checks

| Check | Fails when |
| --- | --- |
| `not-a-stub` | The stub panic from `bridge` is still there |
| `zig-fmt` | `zig fmt --check` would change the file |
| `no-escape-hatches` | The port reaches outside its inputs: `std.heap`, libc allocators, the process, environment, files or stderr, `asm`, `extern fn`, `@embedFile`, `@field`, `@cImport`, or an `@import` other than `std`, `za`, `builtin` |
| `zig-test` | The port's own `test` blocks fail (Debug, all safety checks on) |
| `recorded-replay` | Any recorded case differs from Python, or the port crashes, in any build mode |
| `fresh-cases` | Any of 100+ never-recorded inputs differs from Python |
| `no-leaks` | Replaying under `std.testing.allocator` leaves an allocation unfreed, or the slice freed for a `bytes` return is not the slice that was allocated |
| `no-pasted-answers` | A recorded integer above 65535, or a recorded `bytes` result of at least 4 bytes, appears as a literal in the port but not in the reference |
| `cross-arch` | The port does not compile for a target, or a target that can run here replays any case differently |

`cross-arch` cross-compiles a self-contained replay test (no Python needed)
for the host, x86_64 macOS, and x86_64, aarch64, riscv64 and 32-bit x86
Linux, or the manifest's `targets`. It runs each one natively, through
Rosetta on Apple Silicon, through `qemu-<cpu>`, or in Docker. A target that
only compiled is reported as such and never counted as passing;
`require_run = true` makes it a failure.

A Zig safety panic is evidence, not a harness crash: replay runs in a child
process, and the report says which case triggered it
(`CRASHED at case 6: panic: integer overflow`). A port that passes in
`ReleaseFast` but traps in `ReleaseSafe` relies on undefined behavior.

The test suite proves the gate refuses deliberately broken ports: swapped
results, an overflow, a leak, a hidden `std.heap` allocator, one pasted
answer, a 64-bit-only constant, an x86_64-only bug, an early `exit(0)`, and a
`bytes` allocation longer than the length handed back
([`fixtures/`](fixtures/)), plus a lookup table of the whole corpus,
generated by the test, that passes recorded replay perfectly.

## Evidence

Every run writes to `.zig-anything/<id>/` next to the manifest (git-ignored):

| Path | Contents |
| --- | --- |
| `behavior/` | Recorded cases, fresh gate cases (JSONL) |
| `verification/` | `report.json`, `counterexamples.jsonl`, `gate.json` |
| `leak/` | Generated `leak_test.zig`, `cases.bin`, test log |
| `xarch/` | Generated `replay_test.zig`, one binary and log per target |
| `enabled/` | The library `@accelerate` loads, and `enabled.json` (what was gated) |
| `agent/` | Each round's prompt and log, `history.json` |
| `benchmarks/` | `report.json` with environment and timings |
| `artifacts/` | Built libraries per mode |

## Development

```bash
uv run pytest -q                       # harness tests, in parallel (about 5 minutes)
uv run python -m ziglang build test    # Zig core tests
uv run ruff format . && uv run ruff check --fix .   # Python style, also checked by pytest
```

The compiler is the `ziglang` package pinned in `pyproject.toml`, so every
machine verifies with the same Zig. A system-wide `zig` (for an editor or
ZLS) can be any version; it is never used by the harness.

## Layout

| Path | Role |
| --- | --- |
| `adapters/python/zig_anything/` | Harness: bridge, recorder, verifier, gate, leak and cross-arch checks, agent loop, bench, `enable` and `@accelerate`, CLI |
| `src/za.zig`, `build.zig`, `build.zig.zon` | Zig core: the `za` module that ports import |
| `examples/checksum/` | Migration unit: Adler-32 in Python, its Zig port, the manifest |
| `examples/hexlify/` | Migration unit: CPython `binascii.hexlify`, bytes in and bytes out |
| `fixtures/` | Broken ports the gate must refuse |
| `tests/` | Tests of the harness and the Zig core |
| `docs/architecture.md` | [How the modules, processes and trust boundaries fit together](docs/architecture.md) |
| `docs/specifications/` | [Manifest](docs/specifications/manifest.md), [verification and evidence](docs/specifications/verification.md), [agent loop](docs/specifications/agent-loop.md) |
| `docs/decisions/` | Architecture decision records 0001–0009 |
| `AGENTS.md` | Rules and workflow for coding agents working here |
| `CONTRIBUTING.md` | How to set up, test and propose changes |

## Not yet

- Types beyond `bytes` and integers (`str`, `float` with tolerance, lists,
  structs). A function may take and return `bytes`. It still cannot keep
  state.
- Recording from an existing test suite (`record --from-tests`).
- Shipping an enabled port: the library lives in the git-ignored evidence
  folder of the machine that ran `enable`; there is no wheel or package step.
- Running Linux targets on a Mac without Docker: they are compiled only.
  Cross-arch replay runs `ReleaseSafe` only, and no big-endian target is in
  the default list.
- A performance gate: today a correct but slow port passes.
- Fuzzing, property-based and formal verification (CONCEPT.md levels V3–V7).
- Running as an installed package outside this repository (`za.zig` is found
  relative to the checkout).
- A demo that ports a function inside someone else's project, not a one-line
  wrapper around the standard library.
- Sandboxing: the port runs in the harness's processes, so deliberately
  hostile native code can forge results. The gate stops accidents and
  shortcuts, not attacks; run coding agents in a container
  ([ADR 0008](docs/decisions/0008-exit-code-is-not-proof.md)).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The short version: every fault the
gate claims to catch has a broken port and a test that proves it is refused,
and a change that weakens one of those tests is not accepted. Coding agents
also follow [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE), © 2026 Luan Bui. Ports and generated code in your own
repository are yours.
