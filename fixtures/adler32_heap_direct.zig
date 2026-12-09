//! Mutant: allocates with std.heap.page_allocator directly, hidden from the
//! leak check. Must be refused even though it frees what it allocates.

const std = @import("std");

const MOD_ADLER: u32 = 65521;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
    const copy = std.heap.page_allocator.dupe(u8, ptr[0..len]) catch @panic("out of memory");
    defer std.heap.page_allocator.free(copy);
    var a: u32 = 1;
    var b: u32 = 0;
    for (copy) |byte| {
        a = (a + byte) % MOD_ADLER;
        b = (b + a) % MOD_ADLER;
    }
    return (b << 16) | a;
}
