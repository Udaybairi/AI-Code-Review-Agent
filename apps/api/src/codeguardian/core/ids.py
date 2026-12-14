"""ID helpers. UUIDv7 (time-ordered) via the stdlib when available, else v4."""

from __future__ import annotations

import os
import time
import uuid


def new_uuid() -> uuid.UUID:
    gen = getattr(uuid, "uuid7", None)
    if gen is not None:  # Python 3.14+
        return gen()
    # RFC 9562 UUIDv7: 48-bit unix ms timestamp, version, random bits.
    ms = int(time.time() * 1000)
    rand = int.from_bytes(os.urandom(10), "big")
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= (rand >> 68 & 0xFFF) << 64
    value |= 0b10 << 62
    value |= rand & ((1 << 62) - 1)
    return uuid.UUID(int=value)
