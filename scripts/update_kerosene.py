import json
import os
from datetime import datetime, timezone, timedelta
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
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main() -> None:
    now_kst = datetime.now(KST)
    with urlopen(AVG_JSON_URL, timeout=15) as resp:
        avg_data = json.loads(resp.read().decode("utf-8"))

    base_date = avg_data.get("baseDate") or now_kst.strftime("%Y-%m-%d")
    price = float(avg_data["avgPrice"])
    slot_hour = resolve_slot_hour(now_kst)
    slot_time = f"{slot_hour:02d}:00"
    updated_at = avg_data.get("updatedAt") or now_kst.strftime("%Y-%m-%d %H:%M:%S")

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
        if isinstance(h, int):
            deduped[h] = {
                "date": base_date,
                "slotHour": h,
                "time": item.get("time") or f"{h:02d}:00",
                "price": float(item["price"]),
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
        "product": avg_data.get("product") or "실내등유",
        "unit": avg_data.get("unit") or "원/L",
        "series": series,
    }

    TREND_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
