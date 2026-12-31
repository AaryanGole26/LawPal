"""Who is asking, and how often. Identities come from a verified Supabase token,
never from an id the client sends."""
import hashlib
import os
import re
import threading
import time
from collections import deque

import requests
from flask import request

SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_ANON_KEY") or ""
TOKEN_CACHE_SECONDS = 60
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


class AuthInvalid(Exception):
    pass


class AuthUnavailable(Exception):
    pass


class RateLimiter:
    """Sliding window, in memory, per process."""

    def __init__(self, max_keys=10000):
        self._hits = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def allow(self, key, limit, window=60):
        now = time.monotonic()
        with self._lock:
            if len(self._hits) >= self._max_keys:
                self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - window}
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self):
        with self._lock:
            self._hits.clear()


_token_cache = {}
_token_cache_lock = threading.Lock()


def verify_supabase_token(token):
    """Return the user id for a Supabase access token, asking Supabase to validate it."""
    cache_key = hashlib.sha256(token.encode()).hexdigest()
    now = time.monotonic()
    with _token_cache_lock:
        cached = _token_cache.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]

    if not SUPABASE_URL or not SUPABASE_KEY:
        raise AuthUnavailable("Supabase is not configured")
    try:
        response = requests.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {token}"},
            timeout=10,
        )
    except requests.RequestException as exc:
        raise AuthUnavailable(type(exc).__name__) from exc

    if response.status_code in (400, 401, 403):
        raise AuthInvalid()
    if not response.ok:
        raise AuthUnavailable(f"status {response.status_code}")

    user_id = response.json().get("id")
    if not user_id:
        raise AuthInvalid()
    with _token_cache_lock:
        if len(_token_cache) > 5000:
            _token_cache.clear()
        _token_cache[cache_key] = (now + TOKEN_CACHE_SECONDS, user_id)
    return user_id


def bearer_token():
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None
