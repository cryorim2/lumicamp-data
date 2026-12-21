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
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "LumiCamp-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def calc_status(diff: float) -> str:
    if diff > 0:
        return "상승"
    if diff < 0:
        return "하락"
    return "보합"


def main() -> None:
    api_key = os.environ.get("OPINET_API_KEY", "").strip()
    now_kst = datetime.now(KST)
    today_str = now_kst.strftime("%Y-%m-%d")

    avg_path = ROOT / "kerosene-avg.json"
    sido_path = ROOT / "kerosene-sido.json"
    trend_path = ROOT / "kerosene-trend.json"

    prev_avg = load_json(avg_path, {})
    prev_sido = load_json(sido_path, {"items": []})
    trend = load_json(
        trend_path,
        {
            "baseDate": today_str,
            "product": "실내등유",
            "unit": "원/L",
            "series": [],
        },
    )

    if not api_key:
        print("OPINET_API_KEY is empty; keeping existing JSON files.")
        return

    try:
        # 전국 평균 (실내등유 PRODCD=C004 기준 조회 시 사용)
        avg_url = (
            f"https://www.opinet.co.kr/api/avgAllPrice.do"
            f"?out=json&code={api_key}"
        )
        avg_raw = fetch_json(avg_url)
        oil_list = avg_raw.get("RESULT", {}).get("OIL", [])
        kerosene_row = next(
            (row for row in oil_list if row.get("PRODCD") == "C004"),
            None,
        )
        if kerosene_row and kerosene_row.get("PRICE") is not None:
            new_avg = round(float(kerosene_row["PRICE"]), 1)
            old_avg = float(prev_avg.get("avgPrice", new_avg))
            diff = round(new_avg - old_avg, 1)
            avg_data = {
                "baseDate": today_str,
                "product": "실내등유",
                "unit": "원/L",
                "avgPrice": new_avg,
                "diff": diff,
                "status": calc_status(diff),
            }
            save_json(avg_path, avg_data)

            # 7일 series 갱신 (중복 날짜 방지, 최근 7일 유지)
            series = list(trend.get("series", []))
            existing_map = {item["date"]: float(item["price"]) for item in series if "date" in item and "price" in item}
            existing_map[today_str] = new_avg
            sorted_dates = sorted(existing_map.keys())[-7:]
            trend_data = {
                "baseDate": today_str,
                "product": "실내등유",
                "unit": "원/L",
                "series": [{"date": d, "price": existing_map[d]} for d in sorted_dates],
            }
            save_json(trend_path, trend_data)
    except Exception as exc:
        print(f"Avg update skipped: {type(exc).__name__}")

    try:
        # 시·도별 평균 (실내등유 PRODCD=C004)
        sido_url = (
            f"https://www.opinet.co.kr/api/avgSidoPrice.do"
            f"?out=json&code={api_key}&prodcd=C004"
        )
        sido_raw = fetch_json(sido_url)
        rows = sido_raw.get("RESULT", {}).get("OIL", [])
        if rows:
            prev_map = {
                item.get("name"): float(item.get("price", 0.0))
                for item in prev_sido.get("items", [])
                if item.get("name")
            }
            items = []
            price_by_name = {}
            for row in rows:
                name = str(row.get("SIDONM", "")).strip()
                if not name or row.get("PRICE") is None:
                    continue
                price = round(float(row["PRICE"]), 1)
                old_price = prev_map.get(name, price)
                diff = round(price - old_price, 1)
                price_by_name[name] = price
                items.append(
                    {
                        "name": name,
                        "price": price,
                        "diff": diff,
                        "status": calc_status(diff),
                    }
                )

            # 전남·광주 통합 항목 유지
            jeonnam = price_by_name.get("전남")
            gwangju = price_by_name.get("광주")
            if jeonnam is not None and gwangju is not None:
                merged_price = round((jeonnam + gwangju) / 2.0, 1)
                old_merged = prev_map.get("전남·광주", merged_price)
                merged_diff = round(merged_price - old_merged, 1)
                items.append(
                    {
                        "name": "전남·광주",
                        "price": merged_price,
                        "diff": merged_diff,
                        "status": calc_status(merged_diff),
                    }
                )

            sido_data = {
                "baseDate": today_str,
                "product": "실내등유",
                "unit": "원/L",
                "items": items,
            }
            save_json(sido_path, sido_data)
    except Exception as exc:
        print(f"Sido update skipped: {type(exc).__name__}")


if __name__ == "__main__":
    main()
