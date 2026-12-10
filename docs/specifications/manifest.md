# Migration manifest (`zig-anything.toml`)

Status: implemented in `adapters/python/zig_anything/manifest.py` (MVP).

Every migration unit has one manifest. It is the contract between the Python
reference, the Zig port, and the verification harness. Commands accept either
the manifest path or the directory that contains it.

## Example

```toml
[migration]
id = "adler32"
source_language = "python"
target_language = "zig"

[source]
file = "checksum.py"
symbol = "adler32"

[target]
file = "checksum.zig"
symbol = "adler32"

[signature]
args = ["bytes"]
returns = "u32"

[verification]
require_zero_mismatches = true
build_modes = ["ReleaseSafe", "ReleaseFast"]
cases = 300
seed = 42

[benchmark]
measure_latency = true

[integration]
strategy = "c-abi"
```

## Fields

File paths are relative to the manifest's directory.

| Field | Required | Default | Meaning |
| --- | --- | --- | --- |
| `migration.id` | yes | | Unit name; also the evidence folder and library name |
| `migration.source_language` | no | | Informational; only `python` exists today |
| `migration.target_language` | no | | Informational; only `zig` exists today |
| `source.file` | yes | | Python file holding the reference |
| `source.symbol` | yes | | Reference function name |
| `target.file` | yes | | Zig file holding the port |
| `target.symbol` | yes | | Exported Zig function name |
| `signature.args` | yes | | Argument types, in order (see below) |
| `signature.returns` | yes | | Return type (see below) |
| `verification.build_modes` | no | `["ReleaseSafe", "ReleaseFast"]` | Zig optimize modes to build and verify |
| `verification.cases` | no | `500` | Number of random cases recorded after the edge cases |
| `verification.seed` | no | `0` | Seed for random cases; same seed, same corpus |
| `verification.require_zero_mismatches` | no | `true` | `false` lets a mode pass with mismatches; a crash or build failure still fails. Level V2 in the report still shows the mismatches |
| `verification.targets` | no | `["native", "x86_64-macos", "x86_64-linux", "aarch64-linux", "riscv64-linux", "x86-linux"]` | Zig targets for the `cross-arch` check; `native` is the host |
| `verification.require_run` | no | `false` | `true` fails `cross-arch` when a target compiles but this host cannot run it |

`[benchmark]` and `[integration]` are accepted and ignored for now.

## Supported types

| Manifest type | Python value | C ABI (Zig side) |
| --- | --- | --- |
| `bytes` | `bytes` | argument: `ptr: [*]const u8, len: usize`. Return: see below |
| `u8` `u16` `u32` `u64` | `int` | the same Zig integer type |
| `i8` `i16` `i32` `i64` | `int` | the same Zig integer type |

Argument types are `bytes` and the integer types. Return types are those plus
`bytes`. An unsupported type is rejected when the manifest loads.

A `bytes` argument expands into two C parameters, so the Zig signature for
`args = ["bytes"]`, `returns = "u32"` is:

```zig
export fn adler32(ptr: [*]const u8, len: usize) u32
```

A `bytes` return adds `out_ptr: *[*]u8, out_len: *usize` and the export
returns `void`. The port allocates that exact slice with `za.allocator` and
does not free it. The caller copies the bytes and frees the slice. Length 0
means the port allocated nothing, and the caller does not read `out_ptr`.

```zig
export fn hexlify(data_ptr: [*]const u8, data_len: usize, out_ptr: *[*]u8, out_len: *usize) void
```

Recorded `bytes` results use the same `{"hex": ...}` encoding as `bytes`
arguments. See [0009](../decisions/0009-bytes-return-is-owned.md).

## Limits of the MVP

- Pure, deterministic functions only: no state, no I/O, no global variables.
- If the Python reference raises on an input, that case is recorded with the
  exception name and skipped during replay; the port is not checked on it.
