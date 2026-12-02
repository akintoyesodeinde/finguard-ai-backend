"""Pure Python RFC 9562 UUIDv7 generator and BINARY(16) conversion utilities."""

from __future__ import annotations

import os
import time
import uuid


def generate_uuid7() -> uuid.UUID:
    """Generate a monotonically time-ordered RFC 9562 UUIDv7."""
    unix_ts_ms = int(time.time() * 1000) & 0xFFFFFFFFFFFF
    rand_bytes = os.urandom(10)
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & 0x3FFFFFFFFFFFFFFF

    uuid_int = (
        (unix_ts_ms << 80)
        | (0x7 << 76)
        | (rand_a << 64)
        | (0x2 << 62)
        | rand_b
    )
    return uuid.UUID(int=uuid_int)


def generate_uuid7_bytes() -> bytes:
    """Generate a UUIDv7 directly as 16 raw bytes for MySQL BINARY(16)."""
    return generate_uuid7().bytes


def uuid_to_bytes(value: uuid.UUID | str | bytes) -> bytes:
    """Convert UUID, UUID string, or 16-byte value to BINARY(16)."""
    if isinstance(value, bytes):
        if len(value) != 16:
            raise ValueError(f"Expected 16 bytes for UUID, got {len(value)}")
        return value
    if isinstance(value, uuid.UUID):
        return value.bytes
    return uuid.UUID(str(value)).bytes


def bytes_to_uuid(value: bytes | uuid.UUID | str) -> uuid.UUID:
    """Convert BINARY(16), UUID, or string to uuid.UUID."""
    if isinstance(value, uuid.UUID):
        return value
    if isinstance(value, bytes):
        return uuid.UUID(bytes=value)
    return uuid.UUID(str(value))


def bytes_to_str(value: bytes | uuid.UUID | str | None) -> str | None:
    """Convert BINARY(16) or UUID to canonical hyphenated string."""
    if value is None:
        return None
    return str(bytes_to_uuid(value))
