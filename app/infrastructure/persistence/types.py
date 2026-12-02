"""SQLAlchemy custom column types for MySQL 8.4 LTS."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.dialects.mysql import BINARY
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

from app.core.uuidv7 import bytes_to_uuid, uuid_to_bytes


class BinaryUUID(TypeDecorator[uuid.UUID]):
    """Stores RFC 9562 UUIDv7 values natively as MySQL BINARY(16)."""

    impl = BINARY(16)
    cache_ok = True

    def process_bind_param(
        self, value: uuid.UUID | str | bytes | None, dialect: Dialect
    ) -> bytes | None:
        if value is None:
            return None
        return uuid_to_bytes(value)

    def process_result_value(
        self, value: bytes | uuid.UUID | str | None, dialect: Dialect
    ) -> uuid.UUID | None:
        if value is None:
            return None
        return bytes_to_uuid(value)

    def process_literal_param(self, value: Any, dialect: Dialect) -> str:
        raw = self.process_bind_param(value, dialect)
        if raw is None:
            return "NULL"
        return f"X'{raw.hex()}'"
