//! Mutant: reduces only once at the end instead of every NMAX bytes, so the
//! u32 sums overflow on long inputs. Correct on short inputs, which is why a
//! few unit tests would miss it.
//!
//! Expected evidence: ReleaseSafe traps on integer overflow (the replay
//! process crashes), ReleaseFast silently wraps (mismatches). Different
//! behavior across build modes is exactly what gate 5 looks for.

const MOD_ADLER: u32 = 65521;

export fn adler32(ptr: [*]const u8, len: usize) u32 {
    var a: u32 = 1;
    var b: u32 = 0;
    for (ptr[0..len]) |byte| {
        a += byte;
        b += a;
    }
    return ((b % MOD_ADLER) << 16) | (a % MOD_ADLER);
}
