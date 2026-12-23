import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen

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


def load_existing_trend(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def parse_positive_price(raw: object, field_name: str = "avgPrice") -> float:
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"{field_name} 값이 비어 있거나 올바르지 않습니다.")
    price = float(raw)
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"유효하지 않은 {field_name} 값입니다: {price}")
    return price


def main() -> None:
    now_kst = datetime.now(KST)
    with urlopen(AVG_JSON_URL, timeout=15) as resp:
        avg_data = json.loads(resp.read().decode("utf-8"))

    if not isinstance(avg_data, dict):
        raise ValueError("kerosene-avg.json 형식이 올바르지 않습니다.")

    now_str = now_kst.strftime("%Y-%m-%d %H:%M:%S")
    base_date = str(avg_data.get("baseDate") or now_kst.strftime("%Y-%m-%d"))
    price = parse_positive_price(avg_data.get("avgPrice"))
    slot_hour = resolve_slot_hour(now_kst)
    slot_time = f"{slot_hour:02d}:00"
    updated_at = now_str

    existing = load_existing_trend(TREND_PATH)
    old_series = existing.get("series") if isinstance(existing.get("series"), list) else []

    # 같은 날짜의 기존 슬롯만 유지 (날짜가 바뀌면 새 하루의 슬롯부터 누적)
    same_day_series = [
        item for item in old_series
        if isinstance(item, dict) and item.get("date") == base_date
    ]

    # 동일 slotHour가 있으면 교체, 없으면 추가
    deduped = {}
    for item in same_day_series:
        h = item.get("slotHour")
        if isinstance(h, int) and not isinstance(h, bool):
            try:
                item_price = parse_positive_price(item.get("price"), "price")
            except Exception:
                continue
            deduped[h] = {
                "date": base_date,
                "slotHour": h,
                "time": str(item.get("time") or f"{h:02d}:00"),
                "price": item_price,
            }

    deduped[slot_hour] = {
        "date": base_date,
        "slotHour": slot_hour,
        "time": slot_time,
        "price": price,
    }

    series = [deduped[h] for h in sorted(deduped.keys())]

    payload = {
        "baseDate": base_date,
        "updatedAt": updated_at,
        "product": str(avg_data.get("product") or "실내등유"),
        "unit": str(avg_data.get("unit") or "원/L"),
        "series": series,
    }

    TREND_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
