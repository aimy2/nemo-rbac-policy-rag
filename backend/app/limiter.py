from slowapi import Limiter

from app.security import rate_limit_key
from app.settings import get_settings

limiter = Limiter(
    key_func=rate_limit_key,
    storage_uri=get_settings().redis_url,
    in_memory_fallback_enabled=True,
)
