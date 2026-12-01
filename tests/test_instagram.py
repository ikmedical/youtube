"""인스타그램 릴스 게시 흐름 (외부 API 없이)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import instagram.main as m
from instagram.api import Instagram, InstagramError
from instagram.config import IGConfig
from uploader.sheet import HEADERS, Row

TZ = ZoneInfo("Asia/Seoul")


def cfg(**kw):
    base = dict(
        access_token="tok", api_version="v23.0", api_host="graph.facebook.com", ig_user_id="1",
        upload_mode="auto", sheet_id="s", sheet_tab="shorts",
        caption_template="{title}\n\n{description}", description="고정 설명 {stem}",
        share_to_feed=True, thumb_offset_ms=None, max_wait_minutes=40, max_late_hours=24,
        max_posts_per_run=3, max_attempts=3, process_timeout_minutes=15, stale_hours=3,
        timezone="Asia/Seoul", dry_run=False,
    )
    base.update(kw)
    return IGConfig(**base)


def row(n, publish_at="", **kw):
    r = Row(n, [""] * len(HEADERS))
    r.set("drive_file_id", f"f{n}")
    r.set("file_name", f"숏츠{n}.mp4")
    r.set("status", "success")
    r.set("youtube_video_id", f"yt{n}")
    r.set("title", f"제목{n}")
    r.set("publish_at", publish_at)
    r.set("finished_at", "2026-12-01 01:00:00")
    for k, v in kw.items():
        r.set(k, v)
    return r


def at(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


NOW = datetime(2026, 12, 2, 7, 30, tzinfo=TZ)


def test_caption():
    r = row(1)
    assert m.render_caption("{title}\n\n{description}", r, "설명 {stem}\\n#태그") == "제목1\n\n설명 숏츠1\n#태그"
    assert m.render_caption("{title}\n\n{description}", r, "") == "제목1"
    assert len(m.render_caption("{description}", r, "가" * 3000)) == 2200


def test_plan_selects_due_and_skips_old():
    rows = [
        row(1, at(NOW + timedelta(minutes=30))),  # 곧 → 준비
        row(2, at(NOW + timedelta(hours=3))),  # 아직
        row(3, at(NOW - timedelta(days=3))),  # 연동 전 → skip
        row(4, at(NOW - timedelta(hours=2))),  # 조금 늦음 → 게시
        row(5, at(NOW), status="failed"),  # 유튜브 실패 → 대상 아님
        row(6, at(NOW), ig_status="success"),
        row(7, at(NOW), ig_status="failed", ig_attempts="3"),
        row(8, at(NOW - timedelta(days=3)), ig_status="failed", ig_attempts="1"),  # 재시도는 오래돼도 진행
        row(9, at(NOW), ig_status="uploading", ig_started_at=at(NOW - timedelta(minutes=10))),
        row(10, at(NOW), ig_status="uploading", ig_started_at=at(NOW - timedelta(hours=5))),
    ]
    todo, old = m.plan(rows, cfg(), TZ, NOW)
    assert [p.row.row_number for p in todo] == [8, 4, 10, 1]
    assert [r.row_number for r in old] == [3]


def test_plan_without_publish_at_uses_finished():
    todo, _ = m.plan([row(1, "", finished_at=at(NOW - timedelta(minutes=5)))], cfg(), TZ, NOW)
    assert len(todo) == 1


class FakeSheet:
    rows: list = []
    saved: dict = {}

    def __init__(self, *a, **k):
        pass

    def ensure_ready(self):
        pass

    def load(self):
        return {r.get("drive_file_id"): r for r in FakeSheet.rows}

    def save(self, r):
        FakeSheet.saved[r.row_number] = dict(zip(HEADERS, r.values))


class FakeDrive:
    def __init__(self, *a):
        pass

    def download(self, fid, path):
        with open(path, "wb") as f:
            f.write(b"x")


class FakeHost:
    deleted = []

    def __init__(self, *a):
        pass

    def cleanup_all(self):
        return 0

    def upload(self, path, ext):
        return "https://example/v.mp4", 99

    def resolve(self, url):
        return "https://direct/v.mp4"

    def delete(self, aid):
        FakeHost.deleted.append(aid)


class FakeIG:
    fail = None
    resumable_fail = None
    calls = []

    def __init__(self, *a):
        self.username = "acct"

    def user_id(self):
        return "1"

    def publishing_quota(self):
        return (0, 100)

    def create_reel(self, url, caption, share, thumb):
        FakeIG.calls.append(("create", url, caption))
        return "c1"

    def create_reel_resumable(self, caption, share, thumb):
        FakeIG.calls.append(("create_resumable", caption))
        return "c1"

    def upload_file(self, cid, path):
        if FakeIG.resumable_fail:
            raise FakeIG.resumable_fail
        FakeIG.calls.append(("upload", cid))

    def wait_until_ready(self, cid, timeout, sleep=None):
        if FakeIG.fail:
            e, FakeIG.fail = FakeIG.fail, None
            raise e

    def publish(self, cid):
        FakeIG.calls.append(("publish", cid))
        return "m1"

    def permalink(self, mid):
        return "https://instagram.com/reel/x"


class FakeChat:
    msgs = []

    def send(self, text, mention=False):
        FakeChat.msgs.append((text, mention))


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(m, "Sheet", FakeSheet)
    monkeypatch.setattr(m, "Drive", FakeDrive)
    monkeypatch.setattr(m, "GitHubTempHost", FakeHost)
    monkeypatch.setattr(m, "Instagram", FakeIG)
    monkeypatch.setattr(m, "drive_credentials", lambda c: None)
    FakeSheet.saved, FakeIG.calls, FakeChat.msgs, FakeHost.deleted = {}, [], [], []
    FakeIG.fail = FakeIG.resumable_fail = None


def test_run_publishes_and_waits(env):
    now = datetime.now(TZ)
    FakeSheet.rows = [row(2, at(now + timedelta(minutes=20))), row(3, at(now - timedelta(days=5)))]
    slept = []
    m._run(cfg(api_host="graph.instagram.com"), FakeChat(), sleep=slept.append)
    assert FakeSheet.saved[2]["ig_status"] == "success"
    assert FakeSheet.saved[2]["ig_url"] == "https://instagram.com/reel/x"
    assert FakeSheet.saved[3]["ig_status"] == "skip"
    assert FakeIG.calls[0] == ("create", "https://example/v.mp4", "제목2\n\n고정 설명 숏츠2")
    assert FakeIG.calls[-1] == ("publish", "c1")
    assert slept and 0 < slept[0] <= 20 * 60
    assert FakeHost.deleted == [99]  # 처리 끝나면 임시 파일 삭제


def test_run_retries_with_direct_url(env):
    FakeSheet.rows = [row(2, at(datetime.now(TZ) - timedelta(minutes=5)))]
    FakeIG.fail = InstagramError("인스타그램 영상 처리 실패 (ERROR): x")
    m._run(cfg(upload_mode="url"), FakeChat(), sleep=lambda s: None)
    assert [c[1] for c in FakeIG.calls if c[0] == "create"] == ["https://example/v.mp4", "https://direct/v.mp4"]
    assert FakeSheet.saved[2]["ig_status"] == "success"


def test_run_failure_recorded(env):
    FakeSheet.rows = [row(2, at(datetime.now(TZ) - timedelta(minutes=5)))]
    FakeIG.fail = InstagramError("Invalid OAuth access token", code=190)
    m._run(cfg(), FakeChat(), sleep=lambda s: None)
    assert FakeSheet.saved[2]["ig_status"] == "failed"
    assert FakeSheet.saved[2]["ig_attempts"] == "1"
    assert FakeChat.msgs[-1][1] is True and "토큰" in FakeChat.msgs[-1][0]
    assert FakeHost.deleted == []  # 기본(graph.facebook.com)은 직접 업로드라 임시 파일 없음


def test_run_resumable_default(env):
    FakeSheet.rows = [row(2, at(datetime.now(TZ) - timedelta(minutes=5)))]
    m._run(cfg(), FakeChat(), sleep=lambda s: None)
    assert [c[0] for c in FakeIG.calls] == ["create_resumable", "upload", "publish"]
    assert FakeHost.deleted == []
    assert FakeSheet.saved[2]["ig_status"] == "success"


def test_run_resumable_falls_back_to_url(env):
    FakeSheet.rows = [row(2, at(datetime.now(TZ) - timedelta(minutes=5)))]
    FakeIG.resumable_fail = InstagramError("영상 직접 업로드 실패: nope", code=1)
    m._run(cfg(), FakeChat(), sleep=lambda s: None)
    assert [c[0] for c in FakeIG.calls] == ["create_resumable", "create", "publish"]
    assert FakeHost.deleted == [99]
    assert FakeSheet.saved[2]["ig_status"] == "success"


def test_find_account_by_token():
    ig = Instagram("t")
    resp = {
        "me/accounts": {"data": []},
        "me/businesses": {"data": [{"id": "b1"}]},
        "b1/owned_instagram_accounts": {"data": [{"id": "178", "username": "acct"}]},
        "b1/instagram_accounts": {"data": [{"id": "999", "username": "old"}]},
        "178": {"id": "178", "username": "acct"},
    }

    def call(method, path, **p):
        if path in resp:
            return resp[path]
        raise InstagramError("unsupported", code=100)

    ig._call = call
    assert ig.user_id() == "178" and ig.username == "acct"


def test_wait_until_ready():
    ig = Instagram("t")
    seq = iter([("IN_PROGRESS", ""), ("FINISHED", "")])
    ig.container_status = lambda cid: next(seq)
    ig.wait_until_ready("c", sleep=lambda s: None)
    ig.container_status = lambda cid: ("ERROR", "bad video")
    with pytest.raises(InstagramError, match="처리 실패"):
        ig.wait_until_ready("c", sleep=lambda s: None)


def test_chat_error_webhook_routing(monkeypatch):
    import uploader.chat as c

    sent = []

    class R:
        status_code = 200

    monkeypatch.setattr(c.requests, "post", lambda url, **k: sent.append(url) or R())
    chat = c.Chat("https://ok", mentions="", error_webhook_url="https://err")
    chat.send("성공")
    chat.send("실패", mention=True)
    assert sent == ["https://ok", "https://err"]
    sent.clear()
    chat = c.Chat("https://ok", mentions="", error_webhook_url="")
    chat.send("실패", mention=True)
    assert sent == ["https://ok"]
