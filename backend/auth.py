import time
import requests
from fastapi import Header, HTTPException, Query
from backend.config import settings

_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_CACHE_TTL_SECONDS = 60.0


def auth_is_enabled() -> bool:
    return bool(settings.supabase_url and settings.supabase_publishable_key)


def _verify_supabase_token(token: str) -> str:
    now = time.monotonic()
    cached = _TOKEN_CACHE.get(token)
    if cached and cached[1] > now:
        return cached[0]

    try:
        resp = requests.get(
            f"{settings.supabase_url}/auth/v1/user",
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": settings.supabase_publishable_key,
            },
            timeout=10,
        )
    except requests.RequestException:
        raise HTTPException(503, "Could not verify login session right now.")

    if resp.status_code != 200:
        _TOKEN_CACHE.pop(token, None)
        raise HTTPException(401, "Invalid or expired session. Please log in again.")

    data = resp.json()
    user_id = data.get("id")
    if not user_id:
        raise HTTPException(401, "Invalid user session.")

    if len(_TOKEN_CACHE) > 256:
        _TOKEN_CACHE.clear()
    _TOKEN_CACHE[token] = (user_id, now + _CACHE_TTL_SECONDS)
    return user_id


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def get_current_user_id(authorization: str | None = Header(default=None)) -> str:
    if not auth_is_enabled():
        return "local"
    token = _extract_bearer(authorization)
    if not token:
        raise HTTPException(401, "Please log in to continue.")
    return _verify_supabase_token(token)


def get_file_user_id(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> str:
    if not auth_is_enabled():
        return "local"
    jwt = _extract_bearer(authorization) or (token.strip() if token else None)
    if not jwt:
        raise HTTPException(401, "Please log in to continue.")
    return _verify_supabase_token(jwt)
