import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

KST = timezone(timedelta(hours=9))
UPDATE_HOURS = [1, 2, 9, 12, 16, 19]

AVG_JSON_URL = os.environ.get(
    "KEROSENE_AVG_URL",
    "https://raw.githubusercontent.com/cryorim2/lumicamp-data/main/kerosene-avg.json",
)
TREND_PATH = Path("kerosene-trend.json")


def resolve_slot_hour(now_kst: datetime) -> int:
    active = [h for h in UPDATE_HOURS if h <= now_kst.hour]
    return active[-1] if active else UPDATE_HOURS[-1]


def is_valid_slot_hour(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 23


def parse_positive_price(raw: object, field_name: str = "avgPrice") -> float:
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"{field_name} 값이 비어 있거나 올바르지 않습니다.")
    price = float(raw)
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"유효하지 않은 {field_name} 값입니다: {price}")
    return price


def load_existing_trend(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def fetch_avg_data(url: str) -> dict:
    req = Request(
        url,
        headers={
            "Cache-Control": "no-cache, no-store, max-age=0",
            "Pragma": "no-cache",
        },
    )
    with urlopen(req, timeout=15) as resp:
        raw_text = resp.read().decode("utf-8")
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        raise ValueError("kerosene-avg.json 최상위 형식이 객체(dict)가 아닙니다.")
    return data


def normalize_comparable_series(items: list, target_date: str) -> list[dict]:
    normalized: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("date") != target_date:
            continue
        h = item.get("slotHour")
        if not is_valid_slot_hour(h):
            continue
        try:
            price = parse_positive_price(item.get("price"), "price")
        except Exception:
            continue
        normalized.append(
            {
                "date": target_date,
                "slotHour": h,
                "time": str(item.get("time") or f"{h:02d}:00"),
                "price": price,
            }
        )
    normalized.sort(key=lambda row: row["slotHour"])
    return normalized


def main() -> None:
    now_kst = datetime.now(KST)
    now_str = now_kst.strftime("%Y-%m-%d %H:%M:%S")
    today_str = now_kst.strftime("%Y-%m-%d")

    avg_data = fetch_avg_data(AVG_JSON_URL)

    raw_base_date = avg_data.get("baseDate")
    base_date = str(raw_base_date).strip() if raw_base_date else today_str
    price = parse_positive_price(avg_data.get("avgPrice"), "avgPrice")

    slot_hour = resolve_slot_hour(now_kst)
    slot_time = f"{slot_hour:02d}:00"

    existing = load_existing_trend(TREND_PATH)
    old_series = existing.get("series")
    old_items = old_series if isinstance(old_series, list) else []
    prev_updated_at = str(existing.get("updatedAt") or "")

    deduped: dict[int, dict] = {}
    for item in old_items:
        if not isinstance(item, dict):
            continue
        if item.get("date") != base_date:
            continue
        h = item.get("slotHour")
        if not is_valid_slot_hour(h):
            continue
        try:
            item_price = parse_positive_price(item.get("price"), "price")
        except Exception:
            continue
        existing_collected = str(item.get("collectedAt") or "").strip()
        deduped[h] = {
            "date": base_date,
            "slotHour": h,
            "time": str(item.get("time") or f"{h:02d}:00"),
            "price": item_price,
            "collectedAt": existing_collected or None,
        }

    previous_slot = deduped.get(slot_hour)
    slot_changed = (
        previous_slot is None
        or previous_slot.get("price") != price
        or previous_slot.get("time") != slot_time
    )

    prev_slot_collected = (
        str(previous_slot.get("collectedAt") or "").strip()
        if isinstance(previous_slot, dict)
        else ""
    )

    deduped[slot_hour] = {
        "date": base_date,
        "slotHour": slot_hour,
        "time": slot_time,
        "price": price,
        "collectedAt": now_str if slot_changed else (prev_slot_collected or None),
    }

    series = [deduped[h] for h in sorted(deduped.keys())]

    prev_comparable_series = normalize_comparable_series(old_items, base_date)
    new_comparable_series = normalize_comparable_series(series, base_date)

    has_data_change = (
        existing.get("baseDate") != base_date
        or prev_comparable_series != new_comparable_series
    )

    payload = {
        "baseDate": base_date,
        "updatedAt": now_str if has_data_change else (prev_updated_at or now_str),
        "sourceUpdatedAt": str(avg_data.get("updatedAt") or ""),
        "product": str(avg_data.get("product") or "실내등유"),
        "unit": str(avg_data.get("unit") or "원/L"),
        "series": series,
    }

    print(
        f"[kerosene-trend] now={now_str} baseDate={base_date} "
        f"slot={slot_hour:02d}:00 price={price} changed={has_data_change}"
    )

    TREND_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
