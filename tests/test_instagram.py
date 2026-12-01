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
        share_to_feed=True, thumb_offset_ms=None, max_wait_minutes=40, publish_time="08:00", start_date=None, test_post="",
        publish_window_hours=3, max_attempts=3, process_timeout_minutes=15, stale_hours=3,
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


D = datetime(2026, 12, 2, 8, 0, tzinfo=TZ)  # 12/2 08:00 게시 시각


def ids(todo):
    return [p.row.row_number for p in todo]


def test_plan_one_per_day_prefers_today():
    rows = [
        row(1, at(D - timedelta(days=2)), ig_status="success", ig_published_at=at(D - timedelta(days=1))),
        row(2, at(D - timedelta(days=1)), ig_status="failed", ig_attempts="1"),  # 밀린 것
        row(3, at(D)),  # 오늘 유튜브 공개분 → 우선
        row(4, at(D + timedelta(days=1))),  # 내일 것 → 아직
    ]
    todo, old = plan_at(rows, D - timedelta(minutes=30))
    assert ids(todo) == [3] and todo[0].due == D and old == []
    # 오늘 08:00 전 40분보다 이르면 아직
    assert plan_at(rows, D - timedelta(hours=2))[0] == []
    # 허용 시간(3시간) 지나면 오늘은 안 하고 내일 08:00 로
    todo, _ = plan_at(rows, D + timedelta(hours=4))
    assert todo == []


def test_plan_backlog_when_no_short_today():
    rows = [
        row(1, at(D - timedelta(days=3)), ig_status="success", ig_published_at=at(D - timedelta(days=3))),
        row(2, at(D - timedelta(days=2)), ig_status="failed", ig_attempts="1"),
        row(3, at(D - timedelta(days=1)), ig_status="failed", ig_attempts="1"),
    ]
    assert ids(plan_at(rows, D + timedelta(minutes=10))[0]) == [2]


def test_plan_never_twice_a_day():
    rows = [
        row(1, at(D), ig_status="success", ig_published_at=at(D + timedelta(minutes=2))),
        row(2, at(D - timedelta(days=1)), ig_status="failed", ig_attempts="1"),
    ]
    assert plan_at(rows, D + timedelta(minutes=30))[0] == []
    # 오늘 처리하다 끊긴 것이 있어도 오늘은 더 안 올림
    rows = [
        row(1, at(D), ig_status="uploading", ig_started_at=at(D - timedelta(minutes=5))),
        row(2, at(D - timedelta(days=1)), ig_status="failed", ig_attempts="1"),
    ]
    assert plan_at(rows, D + timedelta(hours=2, minutes=50))[0] == []


def test_plan_first_time_skips_older():
    rows = [row(1, at(D - timedelta(days=3))), row(2, at(D - timedelta(days=1))), row(3, at(D))]
    todo, old = plan_at(rows, D - timedelta(minutes=20))
    assert ids(todo) == [3] and [r.row_number for r in old] == [1, 2]


def test_plan_without_publish_at_uses_finished():
    todo, _ = plan_at([row(1, "", finished_at=at(D - timedelta(hours=3)))], D)
    assert ids(todo) == [1]


def plan_at(rows, now):
    return m.plan(rows, cfg(), TZ, now)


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


def at_offset(minutes, **kw):
    """게시 시각을 지금 + minutes 로 둔 설정과 그 시각 문자열"""
    t = datetime.now(TZ) + timedelta(minutes=minutes)
    return cfg(publish_time=t.strftime("%H:%M"), **kw), at(t)


def test_run_publishes_and_waits(env):
    c, t = at_offset(20, api_host="graph.instagram.com")
    FakeSheet.rows = [row(2, t), row(3, at(datetime.now(TZ) - timedelta(days=5)))]
    slept = []
    m._run(c, FakeChat(), sleep=slept.append)
    assert FakeSheet.saved[2]["ig_status"] == "success"
    assert FakeSheet.saved[2]["ig_url"] == "https://instagram.com/reel/x"
    assert FakeSheet.saved[3]["ig_status"] == "skip"
    assert FakeIG.calls[0] == ("create", "https://example/v.mp4", "제목2\n\n고정 설명 숏츠2")
    assert FakeIG.calls[-1] == ("publish", "c1")
    assert slept and 0 < slept[0] <= 20 * 60
    assert FakeHost.deleted == [99]  # 처리 끝나면 임시 파일 삭제


def test_run_retries_with_direct_url(env):
    c, t = at_offset(-5, upload_mode="url")
    FakeSheet.rows = [row(2, t)]
    FakeIG.fail = InstagramError("인스타그램 영상 처리 실패 (ERROR): x")
    m._run(c, FakeChat(), sleep=lambda s: None)
    assert [c[1] for c in FakeIG.calls if c[0] == "create"] == ["https://example/v.mp4", "https://direct/v.mp4"]
    assert FakeSheet.saved[2]["ig_status"] == "success"


def test_run_failure_recorded(env):
    c, t = at_offset(-5)
    FakeSheet.rows = [row(2, t)]
    FakeIG.fail = InstagramError("Invalid OAuth access token", code=190)
    m._run(c, FakeChat(), sleep=lambda s: None)
    assert FakeSheet.saved[2]["ig_status"] == "failed"
    assert FakeSheet.saved[2]["ig_attempts"] == "1"
    assert FakeChat.msgs[-1][1] is True and "토큰" in FakeChat.msgs[-1][0]
    assert FakeHost.deleted == []  # 기본(graph.facebook.com)은 직접 업로드라 임시 파일 없음


def test_run_resumable_default(env):
    c, t = at_offset(-5)
    FakeSheet.rows = [row(2, t)]
    m._run(c, FakeChat(), sleep=lambda s: None)
    assert [c[0] for c in FakeIG.calls] == ["create_resumable", "upload", "publish"]
    assert FakeHost.deleted == []
    assert FakeSheet.saved[2]["ig_status"] == "success"


def test_run_resumable_falls_back_to_url(env):
    c, t = at_offset(-5)
    FakeSheet.rows = [row(2, t)]
    FakeIG.resumable_fail = InstagramError("영상 직접 업로드 실패: nope", code=1)
    m._run(c, FakeChat(), sleep=lambda s: None)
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


def test_find_account_assigned_and_debug_token():
    ig = Instagram("t")
    resp = {"me/assigned_instagram_accounts": {"data": [{"id": "178", "username": "acct"}]},
            "178": {"id": "178", "username": "acct"}}

    def call(method, path, **p):
        if path in resp:
            return resp[path]
        raise InstagramError("unsupported", code=100)

    ig._call = call
    assert ig.user_id() == "178"
    ig = Instagram("t")
    resp = {"debug_token": {"data": {"granular_scopes": [
        {"scope": "instagram_basic", "target_ids": ["179"]}, {"scope": "pages_show_list", "target_ids": ["5"]}]}},
        "179": {"id": "179", "username": "acct2"}}
    ig._call = call
    assert ig.user_id() == "179"


def test_diagnose_lists_missing_permissions():
    ig = Instagram("t")
    resp = {"me": {"id": "1", "name": "sys"}, "me/permissions": {"data": [{"permission": "instagram_basic", "status": "granted"}]}}
    ig._call = lambda method, path, **p: resp[path]
    out = ig.diagnose()
    assert "instagram_content_publish" in out and "빠진 권한" in out



def test_plan_start_date():
    c = cfg(start_date="2026-12-04")
    rows = [row(1, at(D - timedelta(days=1))), row(2, at(D)), row(3, at(D + timedelta(days=1))),
            row(4, at(D + timedelta(days=2)))]  # D = 12/2
    todo, old = m.plan(rows, c, TZ, D - timedelta(minutes=10))  # 12/2 07:50 → 아직 시작 전
    assert todo == [] and [r.row_number for r in old] == [1, 2, 3]
    todo, _ = m.plan(rows, c, TZ, D + timedelta(days=2, minutes=-10))  # 12/4 07:50
    assert ids(todo) == [4] and todo[0].due == D + timedelta(days=2)


def test_plan_test_post():
    rows = [row(1, at(D)), row(2, at(D), ig_status="skip")]
    todo, old = m.plan(rows, cfg(test_post="숏츠2"), TZ, D + timedelta(hours=9))
    assert ids(todo) == [2] and old == []
    with pytest.raises(SystemExit):
        m.plan([row(1, at(D), ig_status="success")], cfg(test_post="숏츠1.mp4"), TZ, D)
    with pytest.raises(SystemExit):
        m.plan(rows, cfg(test_post="없는파일"), TZ, D)
