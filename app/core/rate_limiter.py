import logging
import time
from collections import defaultdict

from fastapi import HTTPException, status

from app.core.config import get_settings

logger = logging.getLogger("medassist.rate_limiter")

_settings = get_settings()

try:
    import redis
    _redis_client = redis.from_url(_settings.REDIS_URL, decode_responses=True) if _settings.REDIS_URL else None
except ImportError:
    _redis_client = None

_in_memory_store: dict[str, list[float]] = defaultdict(list)


def _get_redis_client():
    return _redis_client


def check_rate_limit(key: str, max_calls: int, period: int, user_id: int):
    limit_key = f"rate_limit:{key}:{user_id}"

    redis_client = _get_redis_client()

    if redis_client is not None:
        try:
            pipe = redis_client.pipeline()
            pipe.zremrangebyscore(limit_key, 0, time.time() - period)
            pipe.zcard(limit_key)
            pipe.zadd(limit_key, {str(time.time()): time.time()})
            pipe.expire(limit_key, period)
            _, current_count, _, _ = pipe.execute()

            if current_count >= max_calls:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Demasiadas solicitudes. Limite: {max_calls} cada {period} segundos.",
                )
            return
        except Exception as exc:
            logger.warning("Redis rate limiter fallback: %s", exc)

    now = time.time()
    _in_memory_store[limit_key] = [
        t for t in _in_memory_store[limit_key] if now - t < period
    ]

    if len(_in_memory_store[limit_key]) >= max_calls:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Demasiadas solicitudes. Limite: {max_calls} cada {period} segundos.",
        )

    _in_memory_store[limit_key].append(now)
