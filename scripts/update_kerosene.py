import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else default
    except Exception:
        return default


def save_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "LumiCamp-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_price(value) -> float | None:
    if value is None:
        return None
    cleaned = str(value).replace(",", "").strip()
    if not cleaned:
        return None
    return float(cleaned)


def calc_status(diff: float) -> str:
    if diff > 0.04:
        return "상승"
    if diff < -0.04:
        return "하락"
    return "보합"


def calc_diff_rate(new_price: float, prev_price: float | None) -> float | None:
    if prev_price is None or prev_price <= 0:
        return None
    return round(((new_price - prev_price) / prev_price) * 100.0, 2)


def extract_oil_rows(raw: dict) -> list[dict]:
    result = raw.get("RESULT") if isinstance(raw, dict) else None
    oil = result.get("OIL") if isinstance(result, dict) else None
    if isinstance(oil, list):
        return [row for row in oil if isinstance(row, dict)]
    if isinstance(oil, dict):
        return [oil]
    return []


def main() -> None:
    api_key = os.environ.get("OPINET_API_KEY", "").strip()
    now_kst = datetime.now(KST)
    today_str = now_kst.strftime("%Y-%m-%d")
    updated_at = now_kst.strftime("%Y-%m-%d %H:%M:%S")

    avg_path = ROOT / "kerosene-avg.json"
    sido_path = ROOT / "kerosene-sido.json"
    trend_path = ROOT / "kerosene-trend.json"

    prev_avg = load_json(avg_path, {})
    prev_sido = load_json(sido_path, {"items": []})
    trend = load_json(
        trend_path,
        {
            "baseDate": today_str,
            "updatedAt": updated_at,
            "product": "실내등유",
            "unit": "원/L",
            "series": [],
        },
    )

    if not api_key:
        print("OPINET_API_KEY is empty; keeping existing JSON files.")
        return

    # 1. 전국 평균 (실내등유 PRODCD=C004)
    try:
        avg_url = f"https://www.opinet.co.kr/api/avgAllPrice.do?out=json&code={api_key}"
        avg_raw = fetch_json(avg_url)
        oil_list = extract_oil_rows(avg_raw)
        kerosene_row = next((row for row in oil_list if row.get("PRODCD") == "C004"), None)
        parsed_avg = parse_price(kerosene_row.get("PRICE")) if kerosene_row else None

        if parsed_avg is not None:
            new_avg = round(parsed_avg, 1)

            series = list(trend.get("series", []))
            existing_map = {
                str(item["date"]): float(item["price"])
                for item in series
                if isinstance(item, dict) and "date" in item and "price" in item
            }
            older_dates = sorted(d for d in existing_map.keys() if d < today_str)

            if older_dates:
                old_avg: float | None = existing_map[older_dates[-1]]
            elif prev_avg.get("baseDate") != today_str and prev_avg.get("avgPrice") is not None:
                old_avg = float(prev_avg["avgPrice"])
            elif prev_avg.get("prevPrice") is not None:
                old_avg = float(prev_avg["prevPrice"])
            else:
                old_avg = None

            if old_avg is not None:
                diff = round(new_avg - old_avg, 1)
                diff_rate = calc_diff_rate(new_avg, old_avg)
            else:
                diff = 0.0
                diff_rate = None

            avg_data = {
                "baseDate": today_str,
                "updatedAt": updated_at,
                "product": "실내등유",
                "unit": "원/L",
                "avgPrice": new_avg,
                "prevPrice": old_avg,
                "diff": diff,
                "diffRate": diff_rate,
                "status": calc_status(diff),
            }
            save_json(avg_path, avg_data)

            existing_map[today_str] = new_avg
            sorted_dates = sorted(existing_map.keys())[-7:]
            trend_data = {
                "baseDate": today_str,
                "updatedAt": updated_at,
                "product": "실내등유",
                "unit": "원/L",
                "series": [{"date": d, "price": existing_map[d]} for d in sorted_dates],
            }
            save_json(trend_path, trend_data)
    except Exception as exc:
        print(f"Avg update skipped: {type(exc).__name__}: {exc}")

    # 2. 시·도별 평균 (실내등유 PRODCD=C004)
    try:
        sido_url = (
            f"https://www.opinet.co.kr/api/avgSidoPrice.do"
            f"?out=json&code={api_key}&prodcd=C004"
        )
        sido_raw = fetch_json(sido_url)
        rows = extract_oil_rows(sido_raw)
        if rows:
            prev_items = prev_sido.get("items", [])
            prev_is_today = prev_sido.get("baseDate") == today_str
            prev_baseline_map: dict[str, float] = {}
            prev_diff_map: dict[str, float] = {}

            for item in prev_items:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name", "")).strip()
                if not name:
                    continue
                if prev_is_today:
                    if item.get("prevPrice") is not None:
                        prev_baseline_map[name] = float(item["prevPrice"])
                    if item.get("diff") is not None:
                        prev_diff_map[name] = float(item["diff"])
                else:
                    if item.get("price") is not None:
                        prev_baseline_map[name] = float(item["price"])

            items = []
            price_by_name: dict[str, float] = {}

            for row in rows:
                name = str(row.get("SIDONM", "")).strip()
                parsed_price = parse_price(row.get("PRICE"))
                if not name or parsed_price is None:
                    continue
                price = round(parsed_price, 1)
                price_by_name[name] = price

                old_price = prev_baseline_map.get(name)
                if old_price is not None:
                    diff = round(price - old_price, 1)
                elif prev_is_today and name in prev_diff_map:
                    diff = round(prev_diff_map[name], 1)
                else:
                    diff = 0.0

                items.append(
                    {
                        "name": name,
                        "price": price,
                        "prevPrice": old_price,
                        "diff": diff,
                        "diffRate": calc_diff_rate(price, old_price),
                        "status": calc_status(diff),
                    }
                )

            jeonnam = price_by_name.get("전남")
            gwangju = price_by_name.get("광주")
            if jeonnam is not None and gwangju is not None:
                merged_price = round((jeonnam + gwangju) / 2.0, 1)
                old_merged = prev_baseline_map.get("전남·광주")
                if old_merged is not None:
                    merged_diff = round(merged_price - old_merged, 1)
                elif prev_is_today and "전남·광주" in prev_diff_map:
                    merged_diff = round(prev_diff_map["전남·광주"], 1)
                else:
                    merged_diff = 0.0

                items.append(
                    {
                        "name": "전남·광주",
                        "price": merged_price,
                        "prevPrice": old_merged,
                        "diff": merged_diff,
                        "diffRate": calc_diff_rate(merged_price, old_merged),
                        "status": calc_status(merged_diff),
                    }
                )

            sido_data = {
                "baseDate": today_str,
                "updatedAt": updated_at,
                "product": "실내등유",
                "unit": "원/L",
                "items": items,
            }
            save_json(sido_path, sido_data)
    except Exception as exc:
        print(f"Sido update skipped: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
