//! Mutant: the bytes handed back are hexlify's, but the allocation is 64
//! bytes longer than the length stored in out_len. Python replay frees the
//! reported slice through the page allocator, which rounds to whole pages,
//! so every case still matches. The leak check frees that same slice under
//! std.testing.allocator, which requires the exact allocation.

const za = @import("za");

const digits = "0123456789abcdef";

fn digit(nibble: u8) u8 {
    return digits[@as(usize, nibble)];
}

export fn hexlify(data_ptr: [*]const u8, data_len: usize, out_ptr: *[*]u8, out_len: *usize) void {
    const n = data_len * 2;
    const buf = za.allocator.alloc(u8, n + 64) catch @panic("out of memory");
    for (data_ptr[0..data_len], 0..) |byte, i| {
        buf[i * 2] = digit(byte >> 4);
        buf[i * 2 + 1] = digit(byte & 0x0f);
    }
    out_ptr.* = buf.ptr;
    out_len.* = n;
}
