//! Zig port of examples/checksum/checksum.py, exported through the C ABI.
//!
//! Not a line-by-line translation: like zlib, it defers the modulo and
//! reduces once per NMAX bytes. NMAX = 5552 is the largest block for which
//! the running sums provably fit in a u32, so ReleaseSafe never traps.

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
    return (b << 16) | a;
}
