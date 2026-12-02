"""Tenant-namespaced Redis cache with graceful degradation and explicit invalidation."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import redis.asyncio as aioredis

from app.core.config import get_settings
from app.core.telemetry import get_logger

logger = get_logger(__name__)

# Blueprint TTL constants (Section 17.4)
TTL_CUSTOMER_FEATURES_SECONDS = 60
TTL_DASHBOARD_AGGREGATES_SECONDS = 30
TTL_ACTIVE_RULES_SECONDS = 300
TTL_MODEL_METADATA_SECONDS = 300


class TenantRedisCache:
    """Non-authoritative Redis cache enforcing strict tenant key isolation."""

    def __init__(self) -> None:
        self._client: aioredis.Redis | None = None
        self._loop_id: int | None = None

    def _get_client(self) -> aioredis.Redis:
        try:
            loop_id: int | None = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = None
        if self._client is None or (loop_id is not None and loop_id != self._loop_id):
            settings = get_settings()
            self._client = aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            self._loop_id = loop_id
        return self._client

    @staticmethod
    def build_key(organization_id: uuid.UUID | str, category: str, identifier: str) -> str:
        return f"fg:{organization_id}:{category}:{identifier}"

    async def ping(self) -> bool:
        try:
            return bool(await self._get_client().ping())
        except Exception:
            return False

    async def get_json(
        self, organization_id: uuid.UUID | str, category: str, identifier: str
    ) -> Any | None:
        key = self.build_key(organization_id, category, identifier)
        try:
            raw = await self._get_client().get(key)
            if raw is None:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.warning("redis_get_failed", category=category, error=str(exc))
            return None

    async def set_json(
        self,
        organization_id: uuid.UUID | str,
        category: str,
        identifier: str,
        value: Any,
        ttl_seconds: int,
    ) -> bool:
        key = self.build_key(organization_id, category, identifier)
        try:
            await self._get_client().setex(key, ttl_seconds, json.dumps(value, default=str))
            return True
        except Exception as exc:
            logger.warning("redis_set_failed", category=category, error=str(exc))
            return False

    async def delete(
        self, organization_id: uuid.UUID | str, category: str, identifier: str
    ) -> None:
        key = self.build_key(organization_id, category, identifier)
        try:
            await self._get_client().delete(key)
        except Exception as exc:
            logger.warning("redis_delete_failed", category=category, error=str(exc))

    async def invalidate_category(
        self, organization_id: uuid.UUID | str, category: str
    ) -> int:
        pattern = f"fg:{organization_id}:{category}:*"
        deleted = 0
        try:
            client = self._get_client()
            keys = [k async for k in client.scan_iter(match=pattern, count=100)]
            if keys:
                deleted = int(await client.delete(*keys))
        except Exception as exc:
            logger.warning("redis_invalidate_failed", category=category, error=str(exc))
        return deleted

    async def check_rate_limit(
        self, bucket_key: str, limit: int, window_seconds: int = 60
    ) -> tuple[bool, int]:
        """Atomic fixed-window counter returning (allowed, current_count)."""
        key = f"fg:ratelimit:{bucket_key}"
        try:
            client = self._get_client()
            pipe = client.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds, nx=True)
            results = await pipe.execute()
            count = int(results[0])
            return count <= limit, count
        except Exception:
            return True, 0

    async def store_pkce_state(self, state: str, payload: dict[str, Any], ttl: int = 600) -> bool:
        try:
            await self._get_client().setex(f"fg:oidc:state:{state}", ttl, json.dumps(payload))
            return True
        except Exception:
            return False

    async def pop_pkce_state(self, state: str) -> dict[str, Any] | None:
        key = f"fg:oidc:state:{state}"
        try:
            client = self._get_client()
            raw = await client.get(key)
            if raw is None:
                return None
            await client.delete(key)
            return json.loads(raw)
        except Exception:
            return None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


_cache_instance: TenantRedisCache | None = None


def get_redis_cache() -> TenantRedisCache:
    global _cache_instance
    if _cache_instance is None:
        _cache_instance = TenantRedisCache()
    return _cache_instance
