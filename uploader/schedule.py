"""공개 예약 시각 계산 (TIMEZONE 기준).

'MON 08:00'   → 매주 월요일 08:00 슬롯 (한 주에 한 개)
'DAILY 08:00' → 매일 08:00 슬롯 (하루에 한 개)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

DAILY_WORDS = {"DAILY", "EVERYDAY", "매일"}
DAYS = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6,
        "월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}


def parse_schedule(raw: str | None) -> tuple[int | None, int, int] | None:
    """'MON 08:00' → (0, 8, 0), 'DAILY 08:00' → (None, 8, 0). 빈 값/none/off → None."""
    if not raw or raw.strip().lower() in ("none", "off", "false", "no"):
        return None
    parts = raw.strip().split()
    if len(parts) != 2:
        raise SystemExit(f"[config] YT_PUBLISH_SCHEDULE 형식 오류: '{raw}' (예: MON 08:00)")
    daily = parts[0].upper() in DAILY_WORDS
    day = None if daily else (DAYS.get(parts[0].upper()[:3]) if parts[0].upper()[:3] in DAYS else DAYS.get(parts[0][:1]))
    hh, _, mm = parts[1].partition(":")
    if (day is None and not daily) or not hh.isdigit() or not (mm or "0").isdigit():
        raise SystemExit(f"[config] YT_PUBLISH_SCHEDULE 형식 오류: '{raw}' (예: MON 08:00 또는 DAILY 08:00)")
    return day, int(hh), int(mm or 0)


def step(sched: tuple[int | None, int, int]) -> timedelta:
    return timedelta(days=1 if sched[0] is None else 7)


def next_publish_at(sched: tuple[int | None, int, int], tz: ZoneInfo, now: datetime | None = None,
                    min_lead: timedelta = timedelta(hours=1)) -> datetime:
    """now + min_lead 이후의 가장 가까운 지정 요일·시각."""
    day, hh, mm = sched
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    earliest = now + min_lead
    cand = earliest.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if day is not None:
        cand += timedelta(days=(day - cand.weekday()) % 7)
    if cand < earliest:
        cand += step(sched)
    return cand


def to_rfc3339_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def next_free_slot(sched: tuple[int | None, int, int], tz: ZoneInfo, occupied: set[str],
                   now: datetime | None = None, min_lead: timedelta = timedelta(hours=1)) -> datetime:
    """다가오는 슬롯부터 한 주씩(DAILY 면 하루씩) 넘기며, 아직 예약된 영상이 없는 첫 슬롯을 고른다.

    occupied: 이미 예약된 시각('YYYY-MM-DD HH:MM', tz 기준) 집합.
    지정 요일·시각(예: 월 08:00)에 정확히 예약된 영상이 있을 때만 그 주가 찬 것으로 본다.
    """
    cand = next_publish_at(sched, tz, now, min_lead)
    for _ in range(520):  # 최대 10년
        if slot_str(cand) not in occupied:
            return cand
        cand += step(sched)
    raise RuntimeError("비어 있는 공개 예약 날짜를 찾지 못했습니다.")


def slot_str(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def slot_key(value: str, tz: ZoneInfo) -> str | None:
    """시트의 'YYYY-MM-DD HH:MM'(tz 기준) 또는 RFC3339(UTC) 문자열 → 'YYYY-MM-DD HH:MM'(tz 기준)."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        if "T" in value:
            return slot_str(datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(tz))
        return slot_str(datetime.fromisoformat(value))
    except ValueError:
        return None
