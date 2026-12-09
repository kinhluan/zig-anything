//! Broken on purpose: wrong only when compiled for x86_64. Stands in for
//! platform-dependent bugs (target-specific code paths, SIMD, intrinsics)
//! that pass on the developer's machine and fail on another architecture.

const builtin = @import("builtin");

const MOD_ADLER: u32 = 65521;
const NMAX: usize = 5552;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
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
    if (builtin.cpu.arch == .x86_64 and len > 1000) b ^= 1;
    return (b << 16) | a;
}
