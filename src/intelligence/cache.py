"""Cache de respuestas y rate limiting. Redis async si está disponible;
si no, degrada a memoria del proceso (el sistema no cae si Redis no está)."""
import hashlib
import logging
import time
from typing import Protocol

from intelligence.config import Settings

log = logging.getLogger(__name__)


class Cache(Protocol):
    backend: str
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str, ttl: int) -> None: ...
    async def hit(self, key: str, window: int) -> int: ...
    async def close(self) -> None: ...


class MemoryCache:
    backend = "memory"

    def __init__(self) -> None:
        self._data: dict[str, tuple[float, str]] = {}
        self._counters: dict[str, tuple[float, int]] = {}

    async def get(self, key: str) -> str | None:
        item = self._data.get(key)
        if item and item[0] > time.monotonic():
            return item[1]
        self._data.pop(key, None)
        return None

    async def set(self, key: str, value: str, ttl: int) -> None:
        self._data[key] = (time.monotonic() + ttl, value)

    async def hit(self, key: str, window: int) -> int:
        now = time.monotonic()
        exp, n = self._counters.get(key, (0.0, 0))
        if exp <= now:
            exp, n = now + window, 0
        self._counters[key] = (exp, n + 1)
        return n + 1

    async def close(self) -> None:
        pass


class RedisCache:
    backend = "redis"

    def __init__(self, client) -> None:
        self._r = client

    async def get(self, key: str) -> str | None:
        return await self._r.get(key)

    async def set(self, key: str, value: str, ttl: int) -> None:
        await self._r.set(key, value, ex=ttl)

    async def hit(self, key: str, window: int) -> int:
        n = await self._r.incr(key)
        if n == 1:
            await self._r.expire(key, window)
        return int(n)

    async def close(self) -> None:
        await self._r.aclose()


async def create_cache(settings: Settings) -> Cache:
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=2)
            await client.ping()
            log.info("Cache: Redis conectado")
            return RedisCache(client)
        except Exception as e:  # noqa: BLE001
            log.warning("Redis no disponible (%s). Usando cache en memoria.", e)
    return MemoryCache()


def question_key(question: str) -> str:
    return "ask:" + hashlib.sha256(" ".join(question.lower().split()).encode()).hexdigest()
