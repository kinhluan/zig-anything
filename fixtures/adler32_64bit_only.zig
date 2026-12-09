//! Broken on purpose: assumes usize is 64 bits. The guard constant does not
//! fit a 32-bit usize, so the port compiles on x86_64 and aarch64 and fails
//! to compile for x86 (32-bit). Only a cross-architecture check sees it.

const MOD_ADLER: u32 = 65521;
const NMAX: usize = 5552;
const MAX_LEN: usize = 1 << 40;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
    if (len > MAX_LEN) return 0;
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
