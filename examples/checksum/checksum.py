"""Reference implementation: Adler-32, written straight from its definition.

`@accelerate` calls the Zig port instead, once `zig-anything enable` has
accepted it; until then, or after `disable`, this Python body runs.
"""

from zig_anything import accelerate

MOD_ADLER = 65521


@accelerate
def adler32(data: bytes) -> int:
    a, b = 1, 0
    for byte in data:
        a = (a + byte) % MOD_ADLER
        b = (b + a) % MOD_ADLER
    return (b << 16) | a
