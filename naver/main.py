"""네이버 클립 반자동 업로드: 올릴 숏츠를 Google Chat 으로 알려 준다. (업로드는 사람이 직접)

실행: python -m naver.main

네이버 클립은 공식 업로드 API 가 없어서, 자동 업로드 대신 매일(또는 매주) 정해진 시각에
"오늘 올릴 숏츠"의 제목·설명·영상 다운로드 링크를 Chat 으로 보낸다. 두 계정 모두에 같은 영상을 올린다.

- 대상: 관리 시트 `shorts` 탭에서 YouTube 업로드가 끝난(status=success) 행
- 고르는 규칙(인스타와 같음): 그날 유튜브에 공개되는 숏츠 우선, 없으면 남은 것 중 공개일이 가장 이른 것
- NAVER_REMINDER_MODE
    daily  : 매일 NAVER_REMINDER_TIME(기본 08:00)에 그날 올릴 1개
    weekly : 매주 NAVER_WEEKLY_DAY(기본 MON) 같은 시각에 앞으로 7일 치(하루 1개) 목록 → 클립 PC 웹에서 한 번에 예약
- 알림을 보낸 행은 nc_status=notified, nc_planned_date(올릴 날), nc_notified_at 기록 → 다시 알리지 않음
  (다시 알리려면 nc_status 를 비우고, 빼려면 skip 으로)
"""
from __future__ import annotations

import logging
import os
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from uploader.chat import Chat
from uploader.config import Config as GoogleConfig
from uploader.google_auth import drive_credentials
from uploader.sheet import Row, Sheet

log = logging.getLogger("naver")

CLIP_UPLOAD_URL = "https://clipcreators.naver.com/"
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
WEEKDAYS_KO = ["월", "화", "수", "목", "금", "토", "일"]
NC_FIELDS = ["nc_status", "nc_planned_date", "nc_notified_at", "nc_accounts", "nc_error"]
RETRY_STATUSES = {"failed", "partial"}  # PC 업로드가 실패·일부 실패한 행은 다음 날 다시 대상


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def _bool(name: str, default: bool) -> bool:
    raw = _env(name)
    return default if not raw else raw.lower() in ("1", "true", "yes", "y", "on")


@dataclass
class NaverConfig:
    sheet_id: str
    sheet_tab: str
    timezone: str
    mode: str  # daily | weekly
    reminder_time: str  # HH:MM
    weekly_day: str  # MON..SUN
    start_date: str  # YYYY-MM-DD, 이 날 이후 유튜브 공개 숏츠만
    description: str
    accounts: list[str]
    max_wait_minutes: int
    force: bool
    dry_run: bool

    @classmethod
    def from_env(cls) -> "NaverConfig":
        return cls(
            sheet_id=_env("SHEET_ID"),
            sheet_tab=_env("SHEET_TAB", "shorts"),
            timezone=_env("TIMEZONE", "Asia/Seoul"),
            mode=_env("NAVER_REMINDER_MODE", "daily").lower(),
            reminder_time=_env("NAVER_REMINDER_TIME", "08:00"),
            weekly_day=_env("NAVER_WEEKLY_DAY", "MON").upper()[:3],
            start_date=_env("NAVER_START_DATE", ""),
            description=_env("NAVER_DESCRIPTION", "").replace("\\n", "\n"),
            accounts=[a.strip() for a in _env("NAVER_ACCOUNTS", "계정1,계정2").split(",") if a.strip()],
            max_wait_minutes=int(_env("NAVER_MAX_WAIT_MINUTES", "40")),
            force=_bool("NAVER_FORCE", False),
            dry_run=_bool("DRY_RUN", False),
        )

    def validate(self) -> None:
        if not self.sheet_id:
            raise SystemExit("[config] SHEET_ID 가 비어 있습니다.")
        if self.mode not in ("daily", "weekly"):
            raise SystemExit("[config] NAVER_REMINDER_MODE 는 daily 또는 weekly 여야 합니다.")
        if self.weekly_day not in WEEKDAYS:
            raise SystemExit("[config] NAVER_WEEKLY_DAY 는 MON~SUN 중 하나여야 합니다.")
        try:
            hh, mm = (int(x) for x in self.reminder_time.split(":"))
            assert 0 <= hh < 24 and 0 <= mm < 60
        except Exception:  # noqa: BLE001
            raise SystemExit("[config] NAVER_REMINDER_TIME 은 HH:MM 형식이어야 합니다. 예) 08:00")
        if self.start_date:
            try:
                date.fromisoformat(self.start_date)
            except ValueError:
                raise SystemExit("[config] NAVER_START_DATE 는 YYYY-MM-DD 형식이어야 합니다.")


def parse_local(value: str, tz: ZoneInfo) -> datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=tz)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)
    except ValueError:
        return None


def parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat((value or "").strip()[:10])
    except ValueError:
        return None


def slot_today(cfg: NaverConfig, now: datetime) -> datetime:
    hh, mm = (int(x) for x in cfg.reminder_time.split(":"))
    return now.replace(hour=hh, minute=mm, second=0, microsecond=0)


@dataclass
class Item:
    day: date
    row: Row
    yt_at: datetime


def candidates(rows: list[Row], cfg: NaverConfig, tz: ZoneInfo, now: datetime) -> list[tuple[datetime, Row]]:
    start = date.fromisoformat(cfg.start_date) if cfg.start_date else None
    out = []
    for r in rows:
        if r.status != "success" or not r.get("youtube_video_id"):
            continue  # 아직 유튜브에 안 올라감
        if r.get("nc_status").strip() and r.get("nc_status").strip().lower() not in RETRY_STATUSES:
            continue  # 이미 알림 보냄(notified) / 직접 처리(done, skip 등)
        yt_at = parse_local(r.get("publish_at"), tz) or parse_local(r.get("finished_at"), tz) or now
        if start and yt_at.date() < start:
            continue  # 시작일 전에 공개된 숏츠는 안 올림
        out.append((yt_at, r))
    return out


def assign(cands: list[tuple[datetime, Row]], days: list[date]) -> list[Item]:
    """하루 1개씩: 그날 유튜브에 공개되는 숏츠 우선, 없으면 남은 것 중 가장 이른 것"""
    left = sorted(cands, key=lambda c: (c[0], c[1].row_number))
    items: list[Item] = []
    for d in days:
        if not left:
            break
        same = [c for c in left if c[0].date() == d]
        pick = same[0] if same else left[0]
        left.remove(pick)
        items.append(Item(d, pick[1], pick[0]))
    return items


def plan(rows: list[Row], cfg: NaverConfig, tz: ZoneInfo, now: datetime) -> tuple[list[Item], datetime | None, str]:
    """(알릴 목록, 보낼 시각, 이유). 목록이 비면 이번 실행은 할 일 없음."""
    slot = slot_today(cfg, now)
    today = slot.date()
    if cfg.start_date and today < date.fromisoformat(cfg.start_date) and not cfg.force:
        return [], None, f"시작일({cfg.start_date}) 전"
    if not cfg.force:
        if cfg.mode == "weekly" and WEEKDAYS[today.weekday()] != cfg.weekly_day:
            return [], None, "오늘은 주간 알림 요일이 아님"
        if now < slot - timedelta(minutes=cfg.max_wait_minutes):
            return [], None, f"{cfg.reminder_time} 전"
        window_start = slot - timedelta(minutes=cfg.max_wait_minutes)
        for r in rows:
            sent = parse_local(r.get("nc_notified_at"), tz)
            # 정해진 시각 전에 수동으로(테스트) 올린 것은 세지 않는다 → 그날 정시 실행도 그대로 진행
            if sent and sent.date() == today and sent >= window_start:
                return [], None, "오늘 이미 처리함"
    n_days = 7 if cfg.mode == "weekly" else 1
    first = today
    if cfg.mode == "weekly":
        # 이미 예약해 둔(알림 보낸) 날짜 다음부터 이어서
        planned = [d for r in rows if r.get("nc_status").strip().lower() == "notified"
                   and (d := parse_date(r.get("nc_planned_date")))]
        if planned and max(planned) >= today:
            first = max(planned) + timedelta(days=1)
            n_days = max(0, (today + timedelta(days=7) - first).days)
    days = [first + timedelta(days=i) for i in range(n_days)]
    items = assign(candidates(rows, cfg, tz, now), days)
    if not items:
        return [], None, "올릴 숏츠 없음"
    return items, max(slot, now) if not cfg.force else now, "ok"


def drive_link(file_id: str) -> str:
    return f"https://drive.google.com/file/d/{file_id}/view"


def title_of(r: Row) -> str:
    return r.get("title") or os.path.splitext(r.get("file_name"))[0]


def day_label(d: date) -> str:
    return f"{d.month}/{d.day}({WEEKDAYS_KO[d.weekday()]})"


def render(items: list[Item], cfg: NaverConfig) -> str:
    accounts = ", ".join(cfg.accounts)
    lines: list[str] = []
    if cfg.mode == "weekly" and len(items) > 1:
        lines.append(f"📅 *네이버 클립 예약 목록* ({day_label(items[0].day)} ~ {day_label(items[-1].day)})")
        lines.append(f"두 계정({accounts}) 모두 각 날짜 {cfg.reminder_time} 으로 예약해 주세요.")
    else:
        lines.append(f"📌 *오늘 네이버 클립에 올릴 숏츠* — {accounts} 두 계정 모두")
    lines.append(f"업로드: {CLIP_UPLOAD_URL}")
    if cfg.description:
        lines.append("")
        lines.append("*설명(공통)*")
        lines.append(cfg.description)
    for it in items:
        lines.append("")
        prefix = f"*{day_label(it.day)} {cfg.reminder_time}* " if cfg.mode == "weekly" else ""
        lines.append(f"{prefix}{title_of(it.row)}")
        lines.append(f"영상: {drive_link(it.row.get('drive_file_id'))}")
    return "\n".join(lines)


def now_str(tz: ZoneInfo) -> str:
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def run_url() -> str:
    server, repo, run_id = (os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    return f"{server}/{repo}/actions/runs/{run_id}" if server and repo and run_id else ""


def make_chat() -> Chat:
    # 알림 자체가 "할 일"이라 태그하되, 오류용 웹훅이 아니라 기본 웹훅으로 보낸다
    return Chat(os.environ.get("GOOGLE_CHAT_WEBHOOK_URL"), error_webhook_url="")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = NaverConfig.from_env()
    chat = make_chat()
    try:
        cfg.validate()
        return _run(cfg, chat)
    except SystemExit as e:
        chat.send(f"❌ *네이버 클립 알림 설정 오류*\n{e}\n{run_url()}", mention=True)
        raise
    except Exception as e:  # noqa: BLE001
        log.error("치명적 오류\n%s", traceback.format_exc())
        chat.send(f"❌ *네이버 클립 알림 실패*\n`{type(e).__name__}: {str(e)[:400]}`\n{run_url()}", mention=True)
        return 1


def _run(cfg: NaverConfig, chat: Chat, sheet: Sheet | None = None, sleep=time.sleep) -> int:
    tz = ZoneInfo(cfg.timezone)
    if sheet is None:
        sheet = Sheet(drive_credentials(GoogleConfig.from_env()), cfg.sheet_id, cfg.sheet_tab)
        sheet.ensure_ready()  # nc_* 칸이 없으면 머리글에 추가
    rows = list(sheet.load().values())
    now = datetime.now(tz)
    items, due, reason = plan(rows, cfg, tz, now)
    log.info("시트 %d행, 알림 대상 %d개 (%s, 모드 %s)", len(rows), len(items), reason, cfg.mode)
    if not items:
        return 0
    text = render(items, cfg)
    if cfg.dry_run:
        log.info("[DRY RUN] %s 에 보낼 알림:\n%s", due.strftime("%m/%d %H:%M"), text)
        return 0
    wait_s = (due - datetime.now(tz)).total_seconds()
    if wait_s > 0:
        log.info("%s 까지 %d분 대기", due.strftime("%H:%M"), int(wait_s // 60) + 1)
        sleep(wait_s)
    chat.send(text, mention=True)
    stamp = now_str(tz)
    for it in items:
        it.row.set("nc_status", "notified")
        it.row.set("nc_planned_date", it.day.isoformat())
        it.row.set("nc_notified_at", stamp)
        sheet.save_fields(it.row, NC_FIELDS)
        log.info("✔ %s → %s", it.row.get("file_name"), it.day.isoformat())
    return 0


if __name__ == "__main__":
    sys.exit(main())
