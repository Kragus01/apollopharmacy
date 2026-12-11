"""Refresh Apollo public JWT and update config.json (optional; product_scraper also auto-refreshes)."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SCRAPER_NETWORK_GUARD", "0")

from apollo_auth import ApolloAuthError, ensure_public_access_token, load_config_file  # noqa: E402


def main() -> int:
    config_path = Path(__file__).resolve().parent / "config.json"
    config = load_config_file(config_path)
    try:
        payload = ensure_public_access_token(config, config_path=config_path, force_refresh=True)
    except ApolloAuthError as error:
        print(f"Apollo token refresh failed: {error}", flush=True)
        return 1
    print(
        f"Apollo public token refreshed (device_id={payload['device_id']}, "
        f"ttl_minutes={payload.get('ttl_minutes')}).",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
