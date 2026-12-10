//! Zig port of CPython's binascii.hexlify: one byte becomes two lowercase hex digits.

const std = @import("std");
const za = @import("za");

const digits = "0123456789abcdef";

fn digit(nibble: u8) u8 {
    return digits[@as(usize, nibble)];
}

export fn hexlify(data_ptr: [*]const u8, data_len: usize, out_ptr: *[*]u8, out_len: *usize) void {
    // `*` wraps in ReleaseFast. Refuse a length that cannot be represented.
    if (data_len > std.math.maxInt(usize) / 2) @panic("hexlify length overflow");
    const n = data_len * 2;
    out_len.* = n;
    if (n == 0) return;
    const buf = za.allocator.alloc(u8, n) catch @panic("out of memory");
    for (data_ptr[0..data_len], 0..) |byte, i| {
        buf[i * 2] = digit(byte >> 4);
        buf[i * 2 + 1] = digit(byte & 0x0f);
    }
    out_ptr.* = buf.ptr;
}
