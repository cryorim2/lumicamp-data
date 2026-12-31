import json
import math
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

KST = timezone(timedelta(hours=9))
UPDATE_HOURS = [1, 2, 9, 12, 16, 19]
API_ENDPOINT = "https://www.opinet.co.kr/api/avgAllPrice.do"
TREND_PATH = Path("kerosene-trend.json")
AVG_PATH = Path("kerosene-avg.json")


def parse_price(value, field="PRICE"):
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field} 값이 비어 있습니다.")
    price = float(str(value).replace(",", ""))
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"잘못된 {field}: {value}")
    return price


def normalize_date(value):
    raw = str(value or "").strip()
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    if len(raw) == 10 and raw[4] == "-":
        return raw
    raise ValueError(f"오피넷 기준일 형식이 올바르지 않습니다: {raw}")


def _fetch_latest_kerosene_once(api_key):
    query = urlencode({"code": api_key, "out": "json"})
    url = f"{API_ENDPOINT}?{query}"
    request = Request(
        url,
        headers={"Accept": "application/json", "Cache-Control": "no-cache, no-store"},
    )
    with urlopen(request, timeout=25) as response:
        if response.status != 200:
            raise RuntimeError(f"오피넷 HTTP 오류: {response.status}")
        root = json.loads(response.read().decode("utf-8-sig"))

    result = root.get("RESULT") if isinstance(root, dict) else None
    if isinstance(result, str):
        raise RuntimeError(f"오피넷 응답 오류: {result}")
    if not isinstance(result, dict):
        raise RuntimeError("오피넷 응답에 RESULT 객체가 없습니다.")

    code = str(result.get("CODE", "000"))
    if code not in ("000", "00"):
        raise RuntimeError(str(result.get("MESSAGE") or f"오피넷 오류 코드 {code}"))

    rows = result.get("OIL", [])
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        raise RuntimeError("오피넷 OIL 데이터 형식이 올바르지 않습니다.")

    row = next(
        (
            item for item in rows
            if isinstance(item, dict)
            and (
                str(item.get("PRODCD") or "").strip() == "C004"
                or "실내등유" in str(item.get("PRODNM") or "").strip()
            )
        ),
        None,
    )
    if row is None:
        available = [
            f"{str(item.get('PRODCD') or '').strip()}:{str(item.get('PRODNM') or '').strip()}"
            for item in rows if isinstance(item, dict)
        ]
        summary = ", ".join(available[:12]) if available else "상품 목록 없음"
        raise RuntimeError(
            "OPINET_KEROSENE_NOT_READY: 오피넷 응답에 실내등유(C004)가 아직 없습니다. "
            f"수신 상품: {summary}"
        )

    price = parse_price(row.get("PRICE"))
    diff_raw = row.get("DIFF")
    diff = float(diff_raw) if diff_raw not in (None, "") else None
    if diff is not None and not math.isfinite(diff):
        diff = None

    base_date = normalize_date(row.get("TRADE_DT") or row.get("DATE"))
    previous_price = price - diff if diff is not None else None
    diff_rate = (diff / previous_price * 100.0) if diff is not None and previous_price and previous_price > 0 else None
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")

    return {
        "baseDate": base_date,
        "updatedAt": now,
        "product": "실내등유",
        "unit": "원/L",
        "avgPrice": price,
        "prevPrice": previous_price,
        "diff": diff,
        "diffRate": diff_rate,
        "status": "상승" if diff is not None and diff > 0 else ("하락" if diff is not None and diff < 0 else "보합"),
    }



def fetch_latest_kerosene(api_key):
    # 오피넷 가격 갱신 직후에는 응답에 실내등유 항목이 늦게 반영될 수 있어 재시도한다.
    max_attempts = 5
    retry_seconds = 90
    for attempt in range(1, max_attempts + 1):
        try:
            return _fetch_latest_kerosene_once(api_key)
        except RuntimeError as error:
            if "OPINET_KEROSENE_NOT_READY" not in str(error):
                raise
            if attempt == max_attempts:
                print(
                    f"[kerosene] 실내등유(C004)가 {max_attempts}회 조회 후에도 "
                    f"게시되지 않아 이번 실행은 데이터 변경 없이 건너뜁니다. 마지막 응답: {error}"
                )
                return None
            print(
                f"[kerosene] 실내등유 데이터 미게시 상태 "
                f"({attempt}/{max_attempts}), {retry_seconds}초 후 재조회: {error}"
            )
            time.sleep(retry_seconds)


def fetch_sido_prices(api_key, base_date, existing_data, national_diff=None):
    query = urlencode({"code": api_key, "out": "json", "prodcd": "C004"})
    url = f"https://www.opinet.co.kr/api/avgSidoPrice.do?{query}"
    request = Request(
        url,
        headers={"Accept": "application/json", "Cache-Control": "no-cache, no-store"},
    )
    with urlopen(request, timeout=25) as response:
        if response.status != 200:
            raise RuntimeError(f"오피넷 시도별 API HTTP 오류: {response.status}")
        root = json.loads(response.read().decode("utf-8-sig"))

    result = root.get("RESULT") if isinstance(root, dict) else None
    if isinstance(result, str):
        raise RuntimeError(f"오피넷 시도별 응답 오류: {result}")
    if not isinstance(result, dict):
        raise RuntimeError("오피넷 시도별 응답에 RESULT 객체가 없습니다.")

    code = str(result.get("CODE", "000"))
    if code not in ("000", "00"):
        raise RuntimeError(str(result.get("MESSAGE") or f"오피넷 시도별 오류 코드 {code}"))

    rows = result.get("OIL", [])
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        raise RuntimeError("오피넷 시도별 OIL 데이터 형식이 올바르지 않습니다.")

    old_items = existing_data.get("items", []) if isinstance(existing_data, dict) else []
    old_history = {}
    if isinstance(old_items, list):
        for item in old_items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("areaName") or item.get("sido") or item.get("name") or "").strip()
            history = item.get("history7d", [])
            if name and isinstance(history, list):
                old_history[name] = history

    items = []
    for row in rows:
        if not isinstance(row, dict) or str(row.get("PRODCD")) != "C004":
            continue
        name = str(row.get("SIDONM") or "").strip()
        area_code = str(row.get("SIDOCD") or "").strip()
        if not name or not area_code:
            continue
        price = parse_price(row.get("PRICE"), "시도별 PRICE")
        diff_raw = row.get("DIFF")
        try:
            diff = float(str(diff_raw).replace(",", "")) if diff_raw not in (None, "") else None
        except (TypeError, ValueError):
            diff = None
        if diff is not None and not math.isfinite(diff):
            diff = None

        # avgSidoPrice의 전국(00) DIFF는 PRICE와 동일하게 내려오는 경우가 있어
        # 전국 평균 API(avgAllPrice)의 전일 대비 DIFF를 사용한다.
        if area_code == "00":
            diff = national_diff

        items.append({
            "areaCode": area_code,
            "areaName": name,
            "price": price,
            "diff": diff,
            "history7d": old_history.get(name, []),
        })

    if not items:
        raise RuntimeError("오피넷 응답에서 시도별 실내등유(C004) 가격을 찾지 못했습니다.")

    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "baseDate": base_date,
        "updatedAt": now,
        "product": "실내등유",
        "unit": "원/L",
        "items": items,
    }


def load_json(path):
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def resolve_slot_hour(now, scheduled_cron=None):
    # 예약 실행은 실제 시작 시각이 늦어져도 GitHub Actions가 전달한 원래 cron으로 슬롯을 결정한다.
    scheduled_slots = {
        "15 16 * * *": 1,  # KST 01:15
        "15 17 * * *": 2,  # KST 02:15
        "15 0 * * *": 9,   # KST 09:15
        "15 3 * * *": 12,  # KST 12:15
        "15 7 * * *": 16,  # KST 16:15
        "15 10 * * *": 19, # KST 19:15
    }
    if scheduled_cron:
        slot_hour = scheduled_slots.get(scheduled_cron.strip())
        if slot_hour is None:
            raise RuntimeError(f"알 수 없는 예약 실행 cron입니다: {scheduled_cron}")
        return slot_hour

    # 수동 실행 등 cron 정보가 없는 경우에만 실제 KST 시각으로 판단한다.
    minute_of_day = now.hour * 60 + now.minute
    nearest = min(UPDATE_HOURS, key=lambda h: abs(h * 60 - minute_of_day))
    if abs(nearest * 60 - minute_of_day) <= 30:
        return nearest
    passed = [h for h in UPDATE_HOURS if h <= now.hour]
    return passed[-1] if passed else UPDATE_HOURS[-1]


def main():
    api_key = os.environ.get("OPINET_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GitHub Secret OPINET_API_KEY가 등록되지 않았습니다.")

    now = datetime.now(KST)
    avg_data = fetch_latest_kerosene(api_key)

    # 오피넷에서 실내등유(C004)를 아직 제공하지 않으면 기존 JSON을 보존하고
    # 이번 실행만 정상 종료한다. 미확인 가격으로 시간대 데이터를 만들지 않는다.
    if avg_data is None:
        print("[kerosene] 기존 가격 및 그래프 데이터는 변경하지 않았습니다.")
        return

    AVG_PATH.write_text(json.dumps(avg_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    base_date = avg_data["baseDate"]
    previous_sido_data = load_json(Path("kerosene-sido.json"))
    sido_data = fetch_sido_prices(api_key, base_date, previous_sido_data, avg_data.get("diff"))
    Path("kerosene-sido.json").write_text(
        json.dumps(sido_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    price = avg_data["avgPrice"]
    scheduled_cron = os.environ.get("OPINET_SCHEDULE_CRON", "").strip()
    slot_hour = resolve_slot_hour(now, scheduled_cron)
    slot_time = f"{slot_hour:02d}:00"

    # GitHub Actions의 예약 실행은 지연될 수 있다. 전날 저녁 예약이
    # 자정을 넘겨 다음 날 실행되면 오늘 저녁 슬롯으로 기록하지 않는다.
    stale_previous_day_schedule = bool(scheduled_cron and slot_hour > now.hour)
    if stale_previous_day_schedule:
        print(
            f"[kerosene] stale schedule ignored for trend: "
            f"scheduled slot={slot_time}, actual KST={now.isoformat(timespec='seconds')}"
        )

    existing = load_json(TREND_PATH)
    old_series = existing.get("series") if isinstance(existing.get("series"), list) else []
    deduped = {}

    for item in old_series:
        if not isinstance(item, dict) or item.get("date") != base_date:
            continue
        hour = item.get("slotHour")
        if not isinstance(hour, int) or isinstance(hour, bool) or hour not in UPDATE_HOURS:
            continue

        # 이전 버전이 자정을 넘긴 19시 예약을 당일 19시로 잘못 기록한
        # 흔적을 제거한다. 수집 시각이 슬롯보다 앞선 미래 슬롯은 유효하지 않다.
        collected_at_raw = item.get("collectedAt")
        try:
            collected_at = datetime.fromisoformat(str(collected_at_raw))
        except (TypeError, ValueError):
            collected_at = None
        if (
            collected_at is not None
            and hour > now.hour
            and collected_at.date() == now.date()
            and collected_at.hour < hour
        ):
            print(
                f"[kerosene] removed invalid future slot={hour:02d}:00 "
                f"recorded at {collected_at.isoformat(timespec='seconds')}"
            )
            continue

        try:
            old_price = parse_price(item.get("price"), "series.price")
        except Exception:
            continue
        deduped[hour] = {
            "date": base_date,
            "slotHour": hour,
            "time": str(item.get("time") or f"{hour:02d}:00"),
            "collectedAt": item.get("collectedAt"),
            "price": old_price,
            "isBackfilled": bool(item.get("isBackfilled", False)),
            **({"backfillReason": item.get("backfillReason")} if item.get("backfillReason") else {}),
        }

    # 자정을 넘겨 도착한 전날 예약은 오늘 그래프에 기록하지 않는다.
    if not stale_previous_day_schedule:
        previous = deduped.get(slot_hour)
        was_backfilled = bool(previous and previous.get("isBackfilled", False))
        changed = previous is None or previous["price"] != price
        deduped[slot_hour] = {
            "date": base_date,
            "slotHour": slot_hour,
            "time": slot_time,
            "collectedAt": now.isoformat(timespec="seconds") if changed or was_backfilled else previous.get("collectedAt"),
            "price": price,
            "isBackfilled": False,
        }

    # 예약 슬롯까지 누락된 과거 시간대를 보충한다.
    # 실제 실행 시각(now.hour)이 아니라 예약 슬롯(slot_hour)을 기준으로
    # 하므로 실행이 늦어져도 아직 오지 않은 시간대를 미리 채우지 않는다.
    # 오피넷은 과거 시간대별 가격을 제공하지 않으므로 현재 조회 가격을
    # 사용하고 isBackfilled=true로 실제 수집값과 구분한다.
    backfilled_hours = []
    if (
        not stale_previous_day_schedule
        and base_date == now.strftime("%Y-%m-%d")
    ):
        for missing_hour in UPDATE_HOURS:
            if missing_hour > slot_hour or missing_hour in deduped:
                continue
            deduped[missing_hour] = {
                "date": base_date,
                "slotHour": missing_hour,
                "time": f"{missing_hour:02d}:00",
                "collectedAt": now.isoformat(timespec="seconds"),
                "price": price,
                "isBackfilled": True,
                "backfillReason": "해당 시간대 수집 누락으로 후속 실행 시 조회한 가격을 보충 기록",
            }
            backfilled_hours.append(missing_hour)

    if backfilled_hours:
        print(
            "[kerosene] backfilled missing slots="
            + ",".join(f"{hour:02d}:00" for hour in backfilled_hours)
            + f" using current price={price}"
        )

    payload = {
        "baseDate": base_date,
        "updatedAt": now.strftime("%Y-%m-%d %H:%M:%S"),
        "product": "실내등유",
        "unit": "원/L",
        "series": [deduped[h] for h in sorted(deduped)],
    }
    TREND_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[kerosene] refreshed baseDate={base_date}, slot={slot_time}, price={price}")


if __name__ == "__main__":
    main()
