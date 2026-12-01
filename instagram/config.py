"""인스타그램 작업 설정 (GitHub Actions secrets / variables)."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or default


def _int(name: str, default: int) -> int:
    raw = _env(name)
    return int(raw) if raw else default


def _bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.lower() in ("1", "true", "yes", "y", "on")


@dataclass
class IGConfig:
    access_token: str | None
    api_version: str
    api_host: str
    ig_user_id: str | None
    upload_mode: str  # auto | resumable | url
    sheet_id: str | None
    sheet_tab: str
    caption_template: str
    description: str
    share_to_feed: bool
    thumb_offset_ms: int | None
    max_wait_minutes: int
    publish_time: str
    start_date: str | None
    test_post: str
    publish_window_hours: int
    max_attempts: int
    process_timeout_minutes: int
    stale_hours: int
    timezone: str
    dry_run: bool

    @classmethod
    def from_env(cls) -> "IGConfig":
        thumb = _env("IG_THUMB_OFFSET_MS")
        return cls(
            access_token=_env("IG_ACCESS_TOKEN"),
            api_version=_env("IG_API_VERSION", "v23.0") or "v23.0",
            # graph.facebook.com: 통합 로그인·시스템 사용자 토큰 / graph.instagram.com: Instagram 로그인 토큰
            api_host=_env("IG_API_HOST", "graph.facebook.com") or "graph.facebook.com",
            ig_user_id=_env("IG_USER_ID"),
            upload_mode=(_env("IG_UPLOAD_MODE", "auto") or "auto").lower(),
            sheet_id=_env("SHEET_ID"),
            sheet_tab=_env("SHEET_TAB", "shorts") or "shorts",
            # {title} 유튜브 제목, {description} IG_DESCRIPTION(해시태그 등), {stem} 파일 이름, {youtube_url}
            caption_template=_env("IG_CAPTION_TEMPLATE", "{title}\n\n{description}") or "{title}\n\n{description}",
            description=_env("IG_DESCRIPTION", "") or "",
            share_to_feed=_bool("IG_SHARE_TO_FEED", True),
            thumb_offset_ms=int(thumb) if thumb else None,
            max_wait_minutes=_int("IG_MAX_WAIT_MINUTES", 40),
            # 인스타그램은 하루 1개, 매일 이 시각에만 게시
            publish_time=_env("IG_PUBLISH_TIME", "08:00") or "08:00",
            publish_window_hours=_int("IG_PUBLISH_WINDOW_HOURS", 3),
            # 이 날짜(YYYY-MM-DD)부터 자동 게시. 그 전에 유튜브에 공개된 숏츠는 자동으로 올리지 않음
            start_date=_env("IG_START_DATE"),
            # 수동 테스트: 이 숏츠(파일 이름 또는 drive_file_id)를 지금 바로 게시
            test_post=_env("IG_TEST_POST", "") or "",
            max_attempts=_int("IG_MAX_ATTEMPTS", 3),
            process_timeout_minutes=_int("IG_PROCESS_TIMEOUT_MINUTES", 15),
            stale_hours=_int("IG_STALE_HOURS", 3),
            timezone=_env("TIMEZONE", "Asia/Seoul") or "Asia/Seoul",
            dry_run=_bool("DRY_RUN", False),
        )

    def validate(self) -> None:
        missing = []
        if not self.sheet_id:
            missing.append("SHEET_ID")
        if not self.access_token and not self.dry_run:
            missing.append("IG_ACCESS_TOKEN")
        try:
            hh, mm = (int(x) for x in self.publish_time.split(":"))
            assert 0 <= hh < 24 and 0 <= mm < 60
        except (ValueError, AssertionError):
            raise SystemExit("[config] IG_PUBLISH_TIME 은 HH:MM 형식이어야 합니다. 예) 08:00") from None
        if self.start_date:
            from datetime import datetime as _dt
            try:
                _dt.strptime(self.start_date, "%Y-%m-%d")
            except ValueError:
                raise SystemExit("[config] IG_START_DATE 는 YYYY-MM-DD 형식이어야 합니다. 예) 2026-12-04") from None
        if self.upload_mode not in ("auto", "resumable", "url"):
            raise SystemExit("[config] IG_UPLOAD_MODE 는 auto / resumable / url 중 하나여야 합니다.")
        if missing:
            raise SystemExit("[config] 다음 값이 비어 있습니다: " + ", ".join(missing))
