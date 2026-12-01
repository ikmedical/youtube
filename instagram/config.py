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
    max_late_hours: int
    max_posts_per_run: int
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
            max_late_hours=_int("IG_MAX_LATE_HOURS", 24),
            max_posts_per_run=_int("IG_MAX_POSTS_PER_RUN", 3),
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
        if self.upload_mode not in ("auto", "resumable", "url"):
            raise SystemExit("[config] IG_UPLOAD_MODE 는 auto / resumable / url 중 하나여야 합니다.")
        if missing:
            raise SystemExit("[config] 다음 값이 비어 있습니다: " + ", ".join(missing))
