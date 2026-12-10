"""Hex encoding, matching CPython's binascii.hexlify.

The reference is the standard library: lowercase digits, no separator.
This file does not define an algorithm of its own.
"""

import binascii

from zig_anything import accelerate


@accelerate
def hexlify(data: bytes) -> bytes:
    return binascii.hexlify(data)
