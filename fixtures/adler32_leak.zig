//! Mutant: correct results, but copies the input through za.allocator and
//! never frees it. Every replay passes; only the leak check can tell.

const za = @import("za");

const MOD_ADLER: u32 = 65521;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
    const copy = za.allocator.dupe(u8, ptr[0..len]) catch @panic("out of memory");
    var a: u32 = 1;
    var b: u32 = 0;
    for (copy) |byte| {
        a = (a + byte) % MOD_ADLER;
        b = (b + a) % MOD_ADLER;
    }
    return (b << 16) | a;
}
