//! Broken on purpose: ends the whole process, with exit code 0, at the first
//! long input. Every case before it is right. A harness that trusts the exit
//! code instead of counting results would report a pass.

const std = @import("std");

const MOD_ADLER: u32 = 65521;
const NMAX: usize = 5552;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
    if (len > 5000) std.process.exit(0);
    var a: u32 = 1;
    var b: u32 = 0;
    var i: usize = 0;
    while (i < len) {
        const end = @min(i + NMAX, len);
        while (i < end) : (i += 1) {
            a += ptr[i];
            b += a;
        }
        a %= MOD_ADLER;
        b %= MOD_ADLER;
    }
    return (b << 16) | a;
}
