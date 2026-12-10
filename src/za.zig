//! Runtime support module that ports import as `@import("za")`.
//!
//! A port that allocates must allocate through `za.allocator`, never through
//! a `std.heap` allocator directly. In a normal build it is the page
//! allocator; under `gate` the leak check swaps in `std.testing.allocator`,
//! which fails the run if anything allocated during a case is not freed.
//!
//! A `bytes` return is the one allocation the port must not free. The caller
//! frees that exact slice, through `za_free` from Python or through
//! `allocator.free` from a generated Zig test.

const std = @import("std");

pub var allocator: std.mem.Allocator = std.heap.page_allocator;

/// Release a slice a port returned. Length 0 allocates nothing, so it is a no-op
/// and does not read `ptr`.
export fn za_free(ptr: [*]u8, len: usize) void {
    if (len == 0) return;
    allocator.free(ptr[0..len]);
}

test "allocator is swappable and leaks are detectable" {
    const saved = allocator;
    defer allocator = saved;
    allocator = std.testing.allocator;
    const buf = try allocator.alloc(u8, 16);
    allocator.free(buf);
}

test "za_free releases an allocation from za.allocator" {
    const saved = allocator;
    defer allocator = saved;
    allocator = std.testing.allocator;
    const buf = try allocator.alloc(u8, 8);
    za_free(buf.ptr, buf.len);
}

test "za_free of length zero does not read the pointer" {
    za_free(undefined, 0);
}
