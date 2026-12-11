from __future__ import annotations

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_DIR.parent / "scraper-common"))

from shared_dispatcher import (
    clear_old_messages_async,
    load_project_config,
    send_alert_async,
)


def load_config():
    return load_project_config(PROJECT_DIR)


async def clear_old_messages(source: str):
    await clear_old_messages_async(source, PROJECT_DIR)


async def send_alert(source: str, message: str, parse_mode: str | None = None) -> bool:
    return await send_alert_async(
        source,
        message,
        project_dir=PROJECT_DIR,
        parse_mode=parse_mode,
    )