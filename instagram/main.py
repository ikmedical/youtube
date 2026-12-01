"""유튜브에 올라간 숏츠를 인스타그램 릴스로 게시한다. 하루 1개, 매일 IG_PUBLISH_TIME(기본 08:00)에만.

실행: python -m instagram.main

- 대상: 관리 시트 `shorts` 탭에서 YouTube 업로드가 끝난(status=success) 행
- 그날 유튜브에 공개되는 숏츠를 우선, 없으면 밀린 것 중 가장 오래된 것 1개
- 게시 시각 IG_MAX_WAIT_MINUTES 전부터 영상을 미리 인스타그램에 넘겨 처리시키고,
  정각까지 기다렸다가 게시한다. (GitHub 예약 실행이 늦게 시작하는 것을 보완)
- 결과는 같은 행의 ig_* 칸에 기록
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from uploader.chat import Chat
from uploader.config import Config as GoogleConfig
from uploader.drive import Drive
from uploader.google_auth import drive_credentials
from uploader.sheet import Row, Sheet

from .api import Instagram, InstagramError
from .config import IGConfig
from .temp_host import GitHubTempHost

log = logging.getLogger("instagram")

MAX_REEL_BYTES = 300 * 1024 * 1024
CAPTION_LIMIT = 2200


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def render_caption(template: str, row: Row, description: str) -> str:
    stem = os.path.splitext(row.get("file_name"))[0]
    values = _SafeDict(
        title=row.get("title") or stem,
        stem=stem,
        name=row.get("file_name"),
        youtube_url=row.get("youtube_url"),
    )
    desc = (description or "").replace("\\n", "\n").format_map(values)
    out = template.replace("\\n", "\n").format_map(values).replace("{description}", desc)
    out = "\n".join(line.rstrip() for line in out.strip().splitlines())
    while "\n\n\n" in out:
        out = out.replace("\n\n\n", "\n\n")
    return out[:CAPTION_LIMIT]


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
        return dt if dt.tzinfo else dt.replace(tzinfo=tz)
    except ValueError:
        return None


@dataclass
class Plan:
    row: Row
    due: datetime
    reason: str


def _attempts(r: Row) -> int:
    try:
        return int(r.get("ig_attempts") or 0)
    except ValueError:
        return 0


def slot_for(cfg: IGConfig, tz: ZoneInfo, now: datetime) -> datetime:
    """지금 처리할(또는 다음) 게시 시각. 오늘 시각+허용 시간이 지났으면 내일."""
    hh, mm = (int(x) for x in cfg.publish_time.split(":"))
    slot = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if now > slot + timedelta(hours=cfg.publish_window_hours):
        slot += timedelta(days=1)
    return slot


def plan(rows: list[Row], cfg: IGConfig, tz: ZoneInfo, now: datetime) -> tuple[list[Plan], list[Row]]:
    """(지금 게시할 행 — 최대 1개, 연동 전이라 건너뛸 행)

    규칙: 인스타그램은 하루에 1개, 매일 IG_PUBLISH_TIME(기본 08:00)에만 게시.
    - 그날 이미 게시(또는 게시 중)한 게 있으면 그날은 더 올리지 않는다 (재시도·수동 실행 포함)
    - 그날 유튜브에 공개되는 숏츠를 우선 올리고, 없으면 밀린 것 중 가장 오래된 것
    - 게시 시각 IG_MAX_WAIT_MINUTES 전부터 준비, 게시 시각 + IG_PUBLISH_WINDOW_HOURS 까지만 게시
    """
    if cfg.test_post:
        return plan_test(rows, cfg, now), []
    slot = slot_for(cfg, tz, now)
    start = None
    if cfg.start_date:
        hh, mm = (int(x) for x in cfg.publish_time.split(":"))
        start = datetime.strptime(cfg.start_date, "%Y-%m-%d").replace(hour=hh, minute=mm, tzinfo=tz)
        slot = max(slot, start)  # 시작일 전에는 자동 게시하지 않음
    first_time = not any(r.get("ig_status").strip() for r in rows)
    too_old: list[Row] = []
    candidates: list[tuple[datetime, Row, str]] = []
    busy_today = False
    for r in rows:
        st = r.get("ig_status").strip().lower()
        pub = parse_local(r.get("ig_published_at"), tz)
        started = parse_local(r.get("ig_started_at"), tz)
        if (st == "success" or r.get("ig_media_id")) and pub and pub.date() == slot.date():
            busy_today = True
        if st == "uploading" and started and (
            now - started < timedelta(hours=cfg.stale_hours) or started.date() == slot.date()
        ):
            busy_today = True  # 처리 중이거나, 오늘 중간에 끊겨 게시됐는지 모름 → 오늘은 더 안 올림
        if r.status != "success" or not r.get("youtube_video_id"):
            continue  # 아직 유튜브에 안 올라감
        if st in ("success", "skip") or r.get("ig_media_id"):
            continue
        yt_at = parse_local(r.get("publish_at"), tz) or parse_local(r.get("finished_at"), tz) or now
        if st == "uploading":
            if started and now - started < timedelta(hours=cfg.stale_hours):
                continue
            reason = "이전 실행 중단 → 재시도"
        elif st == "failed":
            if _attempts(r) >= cfg.max_attempts:
                continue
            reason = f"재시도 {_attempts(r) + 1}/{cfg.max_attempts}"
        else:
            if (start and yt_at.date() < start.date()) or (not start and first_time and yt_at.date() < slot.date()):
                too_old.append(r)  # 시작일(또는 인스타 연동) 전에 공개된 숏츠 → 자동 게시 안 함
                continue
            reason = "new" if not st else f"ig_status='{st}'"
        if yt_at > slot:
            continue  # 유튜브 공개 전에는 올리지 않음
        candidates.append((yt_at, r, reason))
    if busy_today or not candidates or now < slot - timedelta(minutes=cfg.max_wait_minutes):
        return [], too_old
    same_day = [c for c in candidates if c[0].date() == slot.date()]
    yt_at, r, reason = min(same_day or candidates, key=lambda c: (c[0], c[1].row_number))
    return [Plan(r, slot, reason)], too_old


def plan_test(rows: list[Row], cfg: IGConfig, now: datetime) -> list[Plan]:
    """수동 테스트 게시: IG_TEST_POST(파일 이름 또는 drive_file_id)에 맞는 숏츠 1개를 지금 바로 게시"""
    key = cfg.test_post.strip()
    stem = os.path.splitext(key)[0]
    for r in rows:
        name = r.get("file_name")
        if key in (r.get("drive_file_id"), name) or stem == os.path.splitext(name)[0]:
            if r.get("ig_status").strip().lower() == "success" or r.get("ig_media_id"):
                raise SystemExit(f"[test] '{name}' 은(는) 이미 인스타그램에 게시됐습니다.")
            return [Plan(r, now, "테스트 게시")]
    raise SystemExit(f"[test] 시트 숏츠 탭에서 '{key}' 를 찾지 못했습니다. 파일 이름(확장자 포함 또는 제외)이나 drive_file_id 를 넣어 주세요.")


class ReelUploader:
    """영상을 인스타그램에 넘겨 처리 완료(FINISHED)된 컨테이너 ID 를 돌려준다.

    - resumable : 영상 파일을 Meta 서버로 직접 업로드 (graph.facebook.com / 통합 로그인)
    - url       : 이 저장소의 임시 릴리스에 잠깐 올려 공개 URL 로 넘김 (Instagram 로그인 방식, 또는 직접 업로드 실패 시)
    - auto(기본): graph.facebook.com 이면 resumable 먼저, 실패하면 url
    """

    def __init__(self, ig: Instagram, cfg: IGConfig, sleep=time.sleep):
        self.ig = ig
        self.cfg = cfg
        self.sleep = sleep
        mode = cfg.upload_mode
        if mode == "auto":
            mode = "url" if "graph.instagram.com" in cfg.api_host else "resumable"
        self.mode = mode
        self.fallback = cfg.upload_mode == "auto"
        self._host: GitHubTempHost | None = None

    @property
    def host(self) -> GitHubTempHost:
        if self._host is None:
            self._host = GitHubTempHost(os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", ""))
            left = self._host.cleanup_all()
            if left:
                log.info("남아 있던 임시 파일 %d개 정리", left)
        return self._host

    def _wait(self, container: str) -> None:
        self.ig.wait_until_ready(container, self.cfg.process_timeout_minutes * 60, sleep=self.sleep)

    def prepare(self, path: str, ext: str, caption: str) -> str:
        if self.mode == "resumable":
            try:
                container = self.ig.create_reel_resumable(caption, self.cfg.share_to_feed, self.cfg.thumb_offset_ms)
                self.ig.upload_file(container, path)
            except InstagramError as e:
                if not self.fallback or e.token_problem:
                    raise
                log.warning("직접 업로드 실패(%s) → 공개 URL 방식으로 전환", e)
                self.mode = "url"
                return self.prepare(path, ext, caption)
            self._wait(container)
            return container
        return self._prepare_url(path, ext, caption)

    def _prepare_url(self, path: str, ext: str, caption: str) -> str:
        url, asset_id = self.host.upload(path, ext)
        try:
            container = self.ig.create_reel(url, caption, self.cfg.share_to_feed, self.cfg.thumb_offset_ms)
            try:
                self._wait(container)
            except InstagramError as e:
                # GitHub 다운로드 주소는 실제 파일 주소로 넘겨주는(redirect) 방식이라
                # 인스타그램이 따라가지 못했을 수 있다 → 실제 파일 주소로 한 번 더
                direct = self.host.resolve(url)
                if not direct or direct == url or "처리 실패" not in str(e):
                    raise
                log.warning("처리 실패(%s) → 실제 파일 주소로 다시 시도", e)
                container = self.ig.create_reel(direct, caption, self.cfg.share_to_feed, self.cfg.thumb_offset_ms)
                self._wait(container)
            return container
        finally:
            self.host.delete(asset_id)


def now_str(tz: ZoneInfo) -> str:
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def run_url() -> str:
    server, repo, run_id = (os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    return f"{server}/{repo}/actions/runs/{run_id}" if server and repo and run_id else ""


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = IGConfig.from_env()
    chat = Chat(os.environ.get("GOOGLE_CHAT_WEBHOOK_URL"))
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and not (cfg.access_token and cfg.sheet_id):
        log.info("IG_ACCESS_TOKEN / SHEET_ID 가 아직 설정되지 않아 예약 실행을 건너뜁니다.")
        return 0
    try:
        cfg.validate()
        return _run(cfg, chat)
    except SystemExit as e:
        chat.send(f"❌ *인스타그램 설정 오류*\n{e}\n{run_url()}", mention=True)
        raise
    except InstagramError as e:
        log.error("인스타그램 오류\n%s", traceback.format_exc())
        hint = "\n토큰이 만료됐거나 권한이 없습니다. docs/SETUP.md 의 '인스타그램' 부분대로 토큰을 다시 넣어 주세요." if e.token_problem else ""
        chat.send(f"❌ *인스타그램 실행 실패*\n`{str(e)[:400]}`{hint}\n{run_url()}", mention=True)
        return 1
    except Exception as e:  # noqa: BLE001
        log.error("치명적 오류\n%s", traceback.format_exc())
        chat.send(f"❌ *인스타그램 실행 실패*\n`{type(e).__name__}: {str(e)[:400]}`\n{run_url()}", mention=True)
        return 1


def _run(cfg: IGConfig, chat: Chat, sleep=time.sleep) -> int:
    tz = ZoneInfo(cfg.timezone)
    gcfg = GoogleConfig.from_env()
    dcreds = drive_credentials(gcfg)
    sheet = Sheet(dcreds, cfg.sheet_id, cfg.sheet_tab)
    sheet.ensure_ready()  # ig_* 칸이 없으면 머리글에 추가
    rows = list(sheet.load().values())
    now = datetime.now(tz)
    todo, too_old = plan(rows, cfg, tz, now)
    log.info("시트 %d행, 인스타 게시 대상 %d개, 오래돼 건너뜀 %d개", len(rows), len(todo), len(too_old))

    if too_old and not cfg.dry_run:
        for r in too_old:
            r.set("ig_status", "skip")
            r.set("ig_error", "인스타 자동 게시 시작일(또는 연동) 전에 공개된 숏츠. 올리려면 ig_status 를 failed, ig_attempts 를 0 으로 바꾸세요.")
            sheet.save(r)
        chat.send(f"ℹ️ 인스타 자동 게시 시작일 전에 공개된 숏츠 {len(too_old)}개는 인스타그램에 올리지 않습니다. (시트 ig_status=skip)")

    if cfg.dry_run:
        if cfg.access_token:
            try:  # 토큰·계정 ID 확인용
                ig = Instagram(cfg.access_token, cfg.api_version, cfg.api_host, cfg.ig_user_id)
                log.info("[DRY RUN] 인스타그램 계정: @%s (IG_USER_ID = %s)", ig.username or "?", ig.user_id())
            except InstagramError as e:
                log.warning("[DRY RUN] 인스타그램 계정 확인 실패: %s", e)
                log.info("[DRY RUN] 진단: %s", ig.diagnose())
        for p in todo:
            log.info("[DRY RUN] %s → %s 게시 예정 (%s)\n캡션:\n%s", p.row.get("file_name"),
                     p.due.strftime("%m/%d %H:%M"), p.reason, render_caption(cfg.caption_template, p.row, cfg.description))
        return 0
    if not todo:
        return 0

    ig = Instagram(cfg.access_token, cfg.api_version, cfg.api_host, cfg.ig_user_id)
    ig.user_id()
    log.info("인스타그램 계정: @%s (ID %s, %s)", ig.username, ig.user_id(), cfg.api_host)
    quota = ig.publishing_quota()
    if quota:
        log.info("최근 24시간 게시 %d / %d", *quota)
    uploader = ReelUploader(ig, cfg, sleep)
    drive = Drive(dcreds)

    posted = failed = 0
    for p in todo:
        r = p.row
        name = r.get("file_name")
        try:
            attempts = int(r.get("ig_attempts") or 0)
        except ValueError:
            attempts = 0
        r.set("ig_status", "uploading")
        r.set("ig_attempts", attempts + 1)
        r.set("ig_started_at", now_str(tz))
        r.set("ig_error", "")
        sheet.save(r)
        log.info("▶ %s (%s, 게시 %s)", name, p.reason, p.due.strftime("%m/%d %H:%M"))
        tmpdir = tempfile.mkdtemp(prefix="ig-")
        ext = os.path.splitext(name)[1] or ".mp4"
        path = os.path.join(tmpdir, "reel" + ext)
        try:
            drive.download(r.get("drive_file_id"), path)
            size = os.path.getsize(path)
            if size > MAX_REEL_BYTES:
                raise InstagramError(f"파일이 {size / 1024 / 1024:.0f}MB 로 인스타그램 릴스 한도(300MB)를 넘습니다.")
            caption = render_caption(cfg.caption_template, r, cfg.description)
            container = uploader.prepare(path, ext, caption)
            wait_s = (p.due - datetime.now(tz)).total_seconds()
            if wait_s > 0:
                log.info("영상 처리 완료. 게시 시각 %s 까지 %d분 대기", p.due.strftime("%H:%M"), int(wait_s // 60) + 1)
                sleep(wait_s)
            media_id = ig.publish(container)
            r.set("ig_media_id", media_id)
            r.set("ig_status", "success")
            r.set("ig_published_at", now_str(tz))
            sheet.save(r)
            link = ig.permalink(media_id)
            r.set("ig_url", link)
            sheet.save(r)
            posted += 1
            log.info("✔ 게시 완료 %s → %s", name, link or media_id)
            chat.send(f"{r.get('title') or os.path.splitext(name)[0]}\n{link or media_id}")  # 성공 알림은 제목·링크만
        except Exception as e:  # noqa: BLE001
            log.error("✘ 실패 %s\n%s", name, traceback.format_exc())
            failed += 1
            r.set("ig_status", "failed")
            r.set("ig_error", f"{type(e).__name__}: {str(e)[:450]}")
            sheet.save(r)
            n = attempts + 1
            retry = (
                f"다음 실행에서 재시도합니다 ({n}/{cfg.max_attempts})."
                if n < cfg.max_attempts
                else "최대 재시도 횟수에 도달했습니다. 시트에서 ig_status 를 비우면 다시 시도합니다."
            )
            hint = ""
            if isinstance(e, InstagramError) and e.token_problem:
                hint = "\n토큰이 만료됐거나 권한이 없습니다. docs/SETUP.md 의 '인스타그램' 부분대로 토큰을 다시 넣어 주세요."
            chat.send(f"❌ *인스타그램 릴스 게시 실패*\n파일: {name}\n`{str(e)[:300]}`{hint}\n{retry}\n{run_url()}", mention=True)
            if isinstance(e, InstagramError) and e.token_problem:
                break
        finally:
            try:
                if os.path.exists(path):
                    os.remove(path)
                os.rmdir(tmpdir)
            except OSError:
                pass

    log.info("완료: 게시 %d, 실패 %d", posted, failed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
