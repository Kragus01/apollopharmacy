"""Telegram deal alerts for Apollo Pharmacy (same flow/format as Blinkit)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pandas as pd

from dispatcher import clear_old_messages, send_alert

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper-common"))
from shared_config import is_global_product_excluded  # noqa: E402
from shared_deal_filter import filter_smart_deals_dynamic  # noqa: E402

os.chdir(os.path.dirname(os.path.abspath(__file__)))

SOURCE = "apollopharmacy"
ALERT_DEFAULT_THRESHOLD = 70
CONFIG_PATH = "config.json"
ALERTS_EXAMPLE_PATH = "config.alerts.example.json"
CSV_PATH = os.path.join("extracted_content", "apollopharmacy_products.csv")

HEADER_ALIASES = {
    "Availibility": "Availability",
    "Availibilty": "Availability",
    "Discount%": "Discount %",
    "URL": "Product URL",
    "Url": "Product URL",
    "url": "Product URL",
    "Link": "Product URL",
}


def load_config() -> dict:
    if not os.path.exists(CONFIG_PATH):
        config: dict = {}
    else:
        with open(CONFIG_PATH, "r", encoding="utf-8") as file:
            loaded = json.load(file)
        config = loaded if isinstance(loaded, dict) else {}

    if not os.path.exists(ALERTS_EXAMPLE_PATH):
        return config

    with open(ALERTS_EXAMPLE_PATH, "r", encoding="utf-8") as file:
        example = json.load(file)
    example_alerts = example.get("apollopharmacy_alerts") if isinstance(example, dict) else None
    if not isinstance(example_alerts, dict):
        return config

    current_alerts = config.get("apollopharmacy_alerts")
    if not isinstance(current_alerts, dict) or not current_alerts.get("enabled"):
        config["apollopharmacy_alerts"] = example_alerts
    return config


def get_threshold(name: str, custom: dict, default: int) -> int:
    if not name:
        return default
    name_lower = str(name).lower()
    for keyword, thresh in custom.items():
        if keyword.lower() in name_lower:
            return int(thresh)
    return default


def alert_threshold(name: str, custom: dict, default: int, minimum: int) -> int:
    return max(get_threshold(name, custom, default), minimum)


def escape_markdown_text(text: str) -> str:
    escaped = []
    for char in str(text):
        if char in "\\_*`[":
            escaped.append(f"\\{char}")
        else:
            escaped.append(char)
    return "".join(escaped)


def escape_markdown_url(url: str) -> str:
    return str(url).replace("\\", "%5C").replace(")", "%29")


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    rename_map = {col: HEADER_ALIASES[col] for col in df.columns if col in HEADER_ALIASES}
    if rename_map:
        df = df.rename(columns=rename_map)
    return df


async def safe_clear_channel() -> None:
    try:
        await asyncio.wait_for(clear_old_messages(SOURCE), timeout=20)
    except Exception:
        pass


def format_product_block(product: dict) -> str:
    name = escape_markdown_text(str(product.get("Product Name", "Unnamed Product")).strip())
    product_url = escape_markdown_url(str(product.get("Product URL", "")).strip())
    if not product_url:
        sku = str(product.get("SKU", "")).strip()
        product_url = f"https://www.apollopharmacy.in/otc/{sku}" if sku else "https://www.apollopharmacy.in/"

    try:
        disc = int(round(float(product.get("Discount %", 0))))
    except Exception:
        disc = 0

    try:
        price = int(float(product.get("Price", 0))) if pd.notna(product.get("Price")) else 0
    except Exception:
        price = 0

    try:
        mrp = int(float(product.get("MRP", 0))) if pd.notna(product.get("MRP")) else 0
    except Exception:
        mrp = 0

    lines = [
        f"[{name}]({product_url}) ({disc}% off)",
        f"MRP: ₹{mrp:,} | Price: ₹{price:,}",
    ]

    brand = escape_markdown_text(str(product.get("Brand", "")).strip())
    extras = []
    if brand:
        extras.append(f"Brand: {brand}")
    if extras:
        lines.append(" | ".join(extras))

    return "\n".join(lines)


TELEGRAM_MAX_MESSAGE_CHARS = 4000


async def send_batch_alerts(products: list[dict], title: str, batch_size: int = 8) -> None:
    for index in range(0, len(products), batch_size):
        batch = products[index : index + batch_size]
        print(
            f"Apollo Pharmacy sending batch {index // batch_size + 1}/"
            f"{(len(products) + batch_size - 1) // batch_size}"
            f"{' for ' + title if title else ''}"
        )
        product_blocks = [format_product_block(item) for item in batch]
        message = "\n\n".join(product_blocks)
        if title:
            message = f"{escape_markdown_text(title.strip())}\n{message}"
        if len(message) > TELEGRAM_MAX_MESSAGE_CHARS:
            mid = max(1, len(batch) // 2)
            await send_batch_alerts(batch[:mid], title, batch_size=mid)
            await send_batch_alerts(batch[mid:], title, batch_size=max(1, len(batch) - mid))
            return
        try:
            ok = await send_alert(SOURCE, message)
        except Exception as error:
            raise RuntimeError(
                "Telegram send failed. Add the bot as an administrator on the ApolloPharmacy "
                f"channel (id -1003995595517) and retry. Underlying error: {error}"
            ) from error
        if not ok:
            raise RuntimeError(
                "Telegram send failed. Add the bot as an administrator on the ApolloPharmacy channel."
            )
        await asyncio.sleep(1.4)


def _alert_group_series(df: pd.DataFrame) -> pd.Series:
    subcategory = (
        df["Subcategory"].astype(str).str.strip()
        if "Subcategory" in df.columns
        else pd.Series([""] * len(df), index=df.index)
    )
    category = (
        df["Category"].astype(str).str.strip()
        if "Category" in df.columns
        else pd.Series([""] * len(df), index=df.index)
    )
    grouped = subcategory.where(subcategory.ne(""), category)
    return grouped.where(grouped.ne(""), "Apollo Pharmacy")


async def send_high_discount_alert() -> None:
    config = load_config()
    alerts_cfg = config.get("apollopharmacy_alerts", {})

    if not alerts_cfg.get("enabled", False):
        print(
            "Apollo Telegram alerts skipped: apollopharmacy_alerts.enabled is false or missing in config.json.",
            flush=True,
        )
        return

    if not os.path.exists(CSV_PATH):
        print(
            f"Apollo Telegram alerts skipped: CSV not found at {CSV_PATH}. "
            "Run product_scraper.py or main.py first.",
            flush=True,
        )
        return

    minimum_thresh = int(alerts_cfg.get("minimum_threshold", ALERT_DEFAULT_THRESHOLD))
    default_thresh = max(int(alerts_cfg.get("default_threshold", ALERT_DEFAULT_THRESHOLD)), minimum_thresh)
    raw_custom = alerts_cfg.get("custom_thresholds") or {}
    custom_thresh = {
        str(key): int(value)
        for key, value in raw_custom.items()
        if str(value).strip() and int(value) >= minimum_thresh
    }
    exclude_subs = [s.lower() for s in alerts_cfg.get("exclude_subcategories", [])]
    print(
        f"Apollo Telegram alerts: minimum {minimum_thresh}% discount, default {default_thresh}%",
        flush=True,
    )

    df = normalize_columns(pd.read_csv(CSV_PATH, encoding="utf-8"))
    required_columns = ["Product Name", "Discount %", "Price", "MRP"]
    missing_columns = [col for col in required_columns if col not in df.columns]
    if missing_columns:
        print(
            f"Apollo alert skipped: missing columns {missing_columns}. "
            f"CSV columns: {list(df.columns)}"
        )
        await send_alert(SOURCE, "No products matched discount threshold.")
        return

    total_rows = len(df)
    df["Discount %"] = pd.to_numeric(df["Discount %"], errors="coerce").fillna(0)
    df["Price"] = pd.to_numeric(df["Price"], errors="coerce")
    df["MRP"] = pd.to_numeric(df["MRP"], errors="coerce")
    priced_rows = int((df["Price"].fillna(0) > 0).sum())

    if "Availability" in df.columns:
        availability_text = df["Availability"].astype(str).str.strip().str.lower()
        in_stock_mask = availability_text.str.contains("in stock", na=False) | availability_text.eq("available")
        df = df[in_stock_mask | df["Availability"].isna()]
    else:
        print("Apollo alert warning: Availability column missing; keeping all priced rows.")

    after_availability = len(df)
    df = df[~df["Product Name"].apply(is_global_product_excluded)]
    after_global_exclusions = len(df)

    threshold_for = lambda name: alert_threshold(name, custom_thresh, default_thresh, minimum_thresh)
    df = df[df.apply(lambda row: row["Discount %"] >= threshold_for(row["Product Name"]), axis=1)]
    threshold_rows = df.to_dict("records")
    print(f"Apollo Pharmacy smart deal check starting: candidates={len(threshold_rows)}")
    smart_rows = filter_smart_deals_dynamic(
        SOURCE,
        threshold_rows,
        lambda row: threshold_for(row.get("Product Name", "")),
    )
    df = pd.DataFrame(smart_rows)
    after_threshold = len(df)

    print(
        "Apollo alert filter counts: "
        f"total={total_rows}, priced={priced_rows}, "
        f"after_availability={after_availability}, "
        f"after_global_exclusions={after_global_exclusions}, "
        f"after_threshold={after_threshold}"
    )

    if df.empty:
        await send_alert(SOURCE, "No products matched discount threshold.")
        return

    if "Product ID" in df.columns:
        df = df.drop_duplicates(subset=["Product ID"])
    if "SKU" in df.columns:
        df = df.drop_duplicates(subset=["SKU"])

    df["_name_key"] = df["Product Name"].astype(str).str.strip().str.casefold()
    df = df[df["_name_key"].ne("")]
    df = df.sort_values("Discount %", ascending=False)
    df = df.drop_duplicates(subset=["_name_key"], keep="first")

    df["_alert_group"] = _alert_group_series(df)
    if exclude_subs:
        df = df[~df["_alert_group"].astype(str).str.lower().isin(exclude_subs)]

    if df.empty:
        await send_alert(SOURCE, "No products matched discount threshold.")
        return

    for group_name in sorted(df["_alert_group"].dropna().unique()):
        group_df = df[df["_alert_group"] == group_name].sort_values("Discount %", ascending=False)
        if group_df.empty:
            continue
        await send_batch_alerts(group_df.to_dict("records"), str(group_name))


async def run_alerts(stats=None) -> None:
    await safe_clear_channel()
    await send_high_discount_alert()


if __name__ == "__main__":
    asyncio.run(run_alerts())