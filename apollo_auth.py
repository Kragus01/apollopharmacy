"""Apollo Pharmacy public access token (same flow as apollopharmacy.in)."""

from __future__ import annotations

import base64
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from curl_cffi import requests
from curl_cffi.requests.exceptions import ImpersonateError, RequestException

ACCESS_TOKEN_URL = "https://apigateway.apollo247.in/auth-service/accessToken"
AUTH_IMPERSONATE = ("chrome124", "chrome131", "chrome136", "chrome120")
TOKEN_REFRESH_SKEW_SECONDS = 60
REQUEST_TIMEOUT = 30

_CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
_cached: dict[str, Any] | None = None


class ApolloAuthError(RuntimeError):
    pass


def _decode_jwt_exp(token: str) -> float | None:
    try:
        segment = token.split(".", 2)[1]
        padding = "=" * (-len(segment) % 4)
        payload = json.loads(base64.urlsafe_b64decode(segment + padding))
        exp = payload.get("exp")
        return float(exp) if exp is not None else None
    except (ValueError, TypeError, json.JSONDecodeError, IndexError):
        return None


def _expires_at(token: str, ttl_minutes: Any) -> float:
    try:
        ttl = float(ttl_minutes)
    except (TypeError, ValueError):
        ttl = 0.0
    if ttl > 0:
        return time.time() + ttl * 60.0
    jwt_exp = _decode_jwt_exp(token)
    return jwt_exp if jwt_exp is not None else time.time() + 12 * 3600.0


def _token_is_valid(cache: dict[str, Any] | None) -> bool:
    if not isinstance(cache, dict):
        return False
    token = cache.get("token")
    expires_at = cache.get("expires_at")
    if not isinstance(token, str) or not token.strip():
        return False
    try:
        return time.time() < float(expires_at) - TOKEN_REFRESH_SKEW_SECONDS
    except (TypeError, ValueError):
        return False


def load_config_file(path: Path | None = None) -> dict[str, Any]:
    config_path = path or _CONFIG_PATH
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except FileNotFoundError:
        return {}


def save_config_file(config: dict[str, Any], path: Path | None = None) -> None:
    config_path = path or _CONFIG_PATH
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def fetch_public_access_token(*, device_id: str | None = None) -> dict[str, Any]:
    url = f"{ACCESS_TOKEN_URL}?_nonce={uuid.uuid4()}"
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": "https://www.apollopharmacy.in",
        "Referer": "https://www.apollopharmacy.in/",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "cross-site",
    }
    if device_id:
        headers["X-Device-Id"] = device_id

    last_error: Exception | None = None
    for impersonate in AUTH_IMPERSONATE:
        try:
            response = requests.get(
                url,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                impersonate=impersonate,
            )
        except ImpersonateError as error:
            last_error = error
            continue
        except RequestException as error:
            last_error = error
            continue
        if response.status_code == 429:
            last_error = ApolloAuthError(f"HTTP 429 (profile={impersonate})")
            time.sleep(3.0)
            continue
        if not response.ok:
            raise ApolloAuthError(f"accessToken HTTP {response.status_code}: {response.text[:200]}")
        payload = response.json()
        if not isinstance(payload, dict):
            raise ApolloAuthError("accessToken response is not JSON")
        token = payload.get("accessToken")
        resolved_device = payload.get("deviceId") or device_id
        if not isinstance(token, str) or not token.strip():
            raise ApolloAuthError("accessToken missing")
        if not isinstance(resolved_device, str) or not resolved_device.strip():
            raise ApolloAuthError("deviceId missing")
        return {
            "token": token.strip(),
            "device_id": resolved_device.strip(),
            "expires_at": _expires_at(token, payload.get("ttlInMinutes")),
            "ttl_minutes": payload.get("ttlInMinutes"),
        }
    raise ApolloAuthError(f"Could not fetch access token: {last_error}")


def _cache_from_config(config: dict[str, Any]) -> dict[str, Any] | None:
    token = (
        os.environ.get("APOLLO_AUTH_TOKEN")
        or config.get("authorization")
        or config.get("auth_token")
    )
    if not isinstance(token, str) or not token.strip():
        return None
    device_id = config.get("device_id") or config.get("x_device_id") or ""
    expires_at = config.get("token_expires_at")
    if expires_at is None:
        jwt_exp = _decode_jwt_exp(token.strip())
        expires_at = jwt_exp if jwt_exp is not None else time.time() + 3600.0
    effective_expires = float(expires_at)
    jwt_exp = _decode_jwt_exp(token.strip())
    if jwt_exp is not None:
        effective_expires = min(effective_expires, jwt_exp)
    return {
        "token": token.strip(),
        "device_id": str(device_id).strip(),
        "expires_at": effective_expires,
    }


def ensure_public_access_token(
    config: dict[str, Any] | None = None,
    *,
    config_path: Path | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    global _cached
    path = config_path or _CONFIG_PATH
    config = load_config_file(path) if config is None else config

    if not force_refresh and _token_is_valid(_cached):
        remaining = int(float(_cached["expires_at"]) - time.time())  # type: ignore[index]
        print(f"Apollo auth: reusing in-memory token (about {max(0, remaining // 60)} min left).", flush=True)
        return _cached  # type: ignore[return-value]

    if not force_refresh:
        file_cache = _cache_from_config(config)
        if _token_is_valid(file_cache):
            if file_cache and not file_cache.get("device_id"):
                try:
                    fresh = fetch_public_access_token()
                    file_cache["device_id"] = fresh["device_id"]
                except ApolloAuthError:
                    pass
            _cached = file_cache
            remaining = int(float(file_cache["expires_at"]) - time.time())  # type: ignore[index]
            print(
                f"Apollo auth: reusing config token (about {max(0, remaining // 60)} min left); "
                "run refresh_auth_token.py to force a new JWT.",
                flush=True,
            )
            return _cached  # type: ignore[return-value]

    hint = config.get("device_id") or config.get("x_device_id")
    device_hint = hint.strip() if isinstance(hint, str) and hint.strip() else None
    print("Apollo auth: fetching new public access token...", flush=True)
    fresh = fetch_public_access_token(device_id=device_hint)
    _cached = fresh
    config["authorization"] = fresh["token"]
    config["device_id"] = fresh["device_id"]
    config["token_expires_at"] = fresh["expires_at"]
    save_config_file(config, path)
    print(
        f"Apollo auth: saved new token to {path.name} "
        f"(device_id={fresh['device_id']}, ttl_minutes={fresh.get('ttl_minutes')}).",
        flush=True,
    )
    return fresh


def invalidate_cached_token() -> None:
    global _cached
    _cached = None