//! Runtime support module that ports import as `@import("za")`.
//!
//! A port that allocates must allocate through `za.allocator`, never through
//! a `std.heap` allocator directly. In a normal build it is the page
//! allocator; under `gate` the leak check swaps in `std.testing.allocator`,
//! which fails the run if anything allocated during a case is not freed.

const std = @import("std");

pub var allocator: std.mem.Allocator = std.heap.page_allocator;

test "allocator is swappable and leaks are detectable" {
    const saved = allocator;
    defer allocator = saved;
    allocator = std.testing.allocator;
    const buf = try allocator.alloc(u8, 16);
    allocator.free(buf);
}
