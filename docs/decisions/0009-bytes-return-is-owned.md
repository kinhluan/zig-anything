# 0009. A `bytes` return is an owned allocation

- Status: accepted
- Date: 2026-12-10
- Amends: 0004

## Context

The manifest could take `bytes` and return only an integer. A function whose
result is a buffer (hex, base64, a digest) could not be a migration unit.
Returning a pointer across the C ABI needs one owner. Python replay cannot see
Zig allocations, and the page allocator rounds a free up to whole pages, so a
too-long allocation can still produce the right bytes.

## Decision

- `returns = "bytes"` adds two trailing out-parameters, `out_ptr: *[*]u8` and
  `out_len: *usize`, and the exported function returns `void`.
- The port allocates that exact slice with `za.allocator` and does not free it.
  Length 0 means it allocated nothing; the caller does not read `out_ptr`.
- The caller copies the bytes and frees that slice. Python calls `za_free`,
  exported from `src/za.zig`, so the free uses the same allocator global the
  port allocated with. The generated leak and cross-arch tests call
  `za.allocator.free` on the same slice.
- `no-pasted-answers` also flags a recorded `bytes` result of at least 4 bytes
  when the port contains it as a whole string literal, either as those bytes
  or as their hex text, and the reference does not. The match is the whole
  literal, not a substring: a substring scan would treat the hex digits in a
  correct port as every shorter recorded output.

## Consequences

- A port that returns a static or stack buffer fails when the caller frees it.
- A port that frees the result itself double-frees under the leak check.
- A port that allocates more than it reports can pass replay, because
  `page_allocator` unmaps whole pages, and still fail `no-leaks`.
  `fixtures/hexlify_oversize_alloc.zig` is that port.
- `std.testing.allocator` sees only allocations made through `za.allocator`.
  That limit is unchanged from 0005.
