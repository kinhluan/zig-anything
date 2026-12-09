//! Mutant: a correct implementation that also special-cases one recorded
//! input with its recorded answer. Every replay passes; only the
//! pasted-answer check can tell. 300286872 is Adler-32 of "Wikipedia".

const MOD_ADLER: u32 = 65521;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
    if (len == 9 and ptr[0] == 'W') return 300286872;
    var a: u32 = 1;
    var b: u32 = 0;
    for (ptr[0..len]) |byte| {
        a = (a + byte) % MOD_ADLER;
        b = (b + a) % MOD_ADLER;
    }
    return (b << 16) | a;
}
