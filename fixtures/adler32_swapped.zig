//! Mutant: returns the two halves in the wrong order. Must FAIL verification
//! with mismatches in every build mode.

const MOD_ADLER: u32 = 65521;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
    var a: u32 = 1;
    var b: u32 = 0;
    for (ptr[0..len]) |byte| {
        a = (a + byte) % MOD_ADLER;
        b = (b + a) % MOD_ADLER;
    }
    return (a << 16) | b;
}
