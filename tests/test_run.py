"""외부 API 없이 _run 흐름(중복 방지, 실패/할당량 처리)을 검증."""
from zoneinfo import ZoneInfo

import uploader.main as m
from uploader.config import Config
from uploader.drive import DriveFile
from uploader.sheet import HEADERS, Row
from uploader.youtube import QuotaExceeded


class FakeSheet:
    store: dict[int, list[str]] = {}

    def __init__(self, *a, **k):
        pass

    def ensure_ready(self):
        pass

    def load(self):
        rows = {}
        for rn, vals in FakeSheet.store.items():
            rows[vals[0]] = Row(rn, list(vals))
        self._next_row = max(FakeSheet.store, default=1) + 1
        return rows

    def new_row(self):
        rn = self._next_row
        self._next_row += 1
        return Row(rn, [""] * len(HEADERS))

    def save(self, row):
        FakeSheet.store[row.row_number] = list(row.values)


def vid(i):
    return DriveFile(f"f{i}", f"v{i}.mp4", "video/mp4", 1, f"2026-01-0{i}T00:00:00Z", "2026-01-01T00:00:00Z", ["p"])


class FakeDrive:
    files = [vid(1), vid(2), vid(3)]

    def __init__(self, *a):
        pass

    def folder_info(self, fid):
        return {"id": fid, "name": "test"}

    def describe_children(self, fid):
        return ""

    def list_videos(self, *a):
        return list(self.files)

    is_stable = staticmethod(lambda f, n: True)

    def download(self, fid, path):
        open(path, "wb").close()

    def move(self, *a):
        pass

    moved = []

    def move_bundle(self, v, done, per_video_folder=True):
        FakeDrive.moved.append((v.name, done))
        return v.name[:-4] if per_video_folder else ""

    def download_bytes(self, fid):
        return b"img-" + fid.encode()

    def read_text(self, doc):
        return "  설명 본문\r\n\r\n\r\n둘째 줄  "


class FakeYT:
    behaviour = {}

    def __init__(self, *a):
        pass

    def upload(self, path, mime, title, *a):
        b = FakeYT.behaviour.get(title)
        if b == "fail":
            raise RuntimeError("boom")
        if b == "quota":
            raise QuotaExceeded("403 quotaExceeded")
        return "YT_" + title

    added = []
    scheduled = []  # 채널에 이미 걸려 있는 예약(RFC3339)

    thumbs = []
    playlists = {}

    def playlists_by_title(self):
        return dict(FakeYT.playlists)

    def set_thumbnail(self, video_id, data, mime):
        FakeYT.thumbs.append((video_id, data, mime))

    def scheduled_publish_times(self, **kw):
        return list(FakeYT.scheduled)

    def add_to_playlist(self, video_id, playlist_id):
        FakeYT.added.append((video_id, playlist_id))


class FakeChat:
    msgs = []

    def send(self, t, mention=False):
        FakeChat.msgs.append(t)


def setup(monkeypatch):
    monkeypatch.setattr(m, "Sheet", FakeSheet)
    monkeypatch.setattr(m, "Drive", FakeDrive)
    monkeypatch.setattr(m, "YouTube", FakeYT)
    monkeypatch.setattr(m, "drive_credentials", lambda c: None)
    monkeypatch.setattr(m, "youtube_credentials", lambda c: None)
    FakeSheet.store = {}
    FakeChat.msgs = []


def cfg(monkeypatch, **env):
    base = dict(DRIVE_FOLDER_ID="p", SHEET_ID="s", DRIVE_REFRESH_TOKEN="x", MAX_UPLOADS_PER_RUN="5",
                REQUIRE_DESCRIPTION_FILE="false")
    base.update(env)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    return Config.from_env()


def status_map():
    return {v[0]: (v[HEADERS.index("status")], v[HEADERS.index("attempts")]) for v in FakeSheet.store.values()}


def test_flow(monkeypatch):
    setup(monkeypatch)
    c = cfg(monkeypatch)
    tz = ZoneInfo("Asia/Seoul")
    FakeYT.behaviour = {"v2": "fail", "v3": "quota"}
    m._run(c, FakeChat(), tz)
    assert status_map() == {"f1": ("success", "1"), "f2": ("failed", "1"), "f3": ("queued", "0")}

    # 두 번째 실행: f1 은 다시 올리지 않고, f2 재시도, f3 이어서
    FakeYT.behaviour = {}
    m._run(c, FakeChat(), tz)
    assert status_map() == {"f1": ("success", "1"), "f2": ("success", "2"), "f3": ("success", "1")}
    assert len(FakeSheet.store) == 3  # 중복 행 없음

    # 세 번째 실행: 아무것도 안 올림
    before = len(FakeChat.msgs)
    m._run(c, FakeChat(), tz)
    assert len(FakeChat.msgs) == before


def test_max_per_run(monkeypatch):
    setup(monkeypatch)
    c = cfg(monkeypatch, MAX_UPLOADS_PER_RUN="2")
    FakeYT.behaviour = {}
    m._run(c, FakeChat(), ZoneInfo("Asia/Seoul"))
    assert len(FakeSheet.store) == 2


def test_playlist(monkeypatch):
    setup(monkeypatch)
    FakeYT.behaviour = {}
    FakeYT.added = []
    files = [vid(1), vid(2)]
    files[1].folder_name = "강의"
    monkeypatch.setattr(FakeDrive, "files", files)
    c = cfg(monkeypatch, YT_PLAYLIST_ID="https://www.youtube.com/playlist?list=PLdefault&si=x",
            YT_PLAYLIST_MAP="강의=PLlecture; 기타=PLetc")
    m._run(c, FakeChat(), ZoneInfo("Asia/Seoul"))
    assert FakeYT.added == [("YT_v1", "PLdefault"), ("YT_v2", "PLlecture")]
    assert {v[0]: v[HEADERS.index("playlist_id")] for v in FakeSheet.store.values()} == {
        "f1": "PLdefault", "f2": "PLlecture"}


def test_description_file(monkeypatch):
    setup(monkeypatch)
    FakeYT.behaviour = {}
    got = {}
    orig = FakeYT.upload

    def spy(self, path, mime, title, description, *a):
        got[title] = description
        return orig(self, path, mime, title, description, *a)

    monkeypatch.setattr(FakeYT, "upload", spy)
    files = [vid(1), vid(2), vid(3)]
    files[0].description_file = {"id": "d1", "name": "v1.docx", "mimeType": "x", "parents": ["p"]}
    monkeypatch.setattr(FakeDrive, "files", files)
    tz = ZoneInfo("Asia/Seoul")
    today = m.datetime.now(tz).date()
    tomorrow = (today + m.timedelta(days=1)).isoformat()

    # 설명 파일이 없으면 보류 + 알림, 다음날 다시 확인
    monkeypatch.delenv("REQUIRE_DESCRIPTION_FILE", raising=False)
    assert Config.from_env().require_description_file is True  # 기본값
    c = cfg(monkeypatch, REQUIRE_DESCRIPTION_FILE="true")
    m._run(c, FakeChat(), tz)
    assert got == {"v1": "설명 본문\n\n둘째 줄"}
    st = {v[0]: (v[HEADERS.index("status")], v[HEADERS.index("next_try_date")]) for v in FakeSheet.store.values()}
    assert st == {"f1": ("success", ""), "f2": ("waiting", tomorrow), "f3": ("waiting", tomorrow)}
    assert sum("보류" in t for t in FakeChat.msgs) == 1

    # 같은 날 다시 실행: 파일이 생겨도 다음날까지 기다리고, 알림도 다시 안 보냄
    files[1].description_file = {"id": "d2", "name": "v2.docx", "mimeType": "x", "parents": ["p"]}
    n = len(FakeChat.msgs)
    m._run(c, FakeChat(), tz)
    assert "v2" not in got and len(FakeChat.msgs) == n

    # 다음날: v2 는 업로드, v3 는 여전히 없으므로 다시 알림 후 하루 더 대기
    for vals in FakeSheet.store.values():
        if vals[HEADERS.index("status")] == "waiting":
            vals[HEADERS.index("next_try_date")] = today.isoformat()
    m._run(c, FakeChat(), tz)
    st = {v[0]: (v[HEADERS.index("status")], v[HEADERS.index("next_try_date")]) for v in FakeSheet.store.values()}
    assert st["f2"] == ("success", "") and st["f3"] == ("waiting", tomorrow)
    assert sum("보류" in t for t in FakeChat.msgs) == 2
    assert len(FakeSheet.store) == 3

    # 옵션 끄면 설명 없이 바로 업로드
    c = cfg(monkeypatch, REQUIRE_DESCRIPTION_FILE="false")
    for vals in FakeSheet.store.values():
        if vals[0] == "f3":
            vals[HEADERS.index("next_try_date")] = today.isoformat()
    m._run(c, FakeChat(), tz)
    assert got["v3"] == ""


def test_mentions_only_on_failure(monkeypatch):
    setup(monkeypatch)
    sent = []
    monkeypatch.setattr(m.Chat, "send", lambda self, t, mention=False: sent.append((t[:12], mention)), raising=False)
    from uploader.chat import Chat
    chat = Chat(None, "123")
    FakeYT.behaviour = {"v2": "fail"}
    monkeypatch.setattr(FakeDrive, "files", [vid(1), vid(2)])
    m._run(cfg(monkeypatch), chat, ZoneInfo("Asia/Seoul"))
    assert [mention for _, mention in sent] == [False, True]


def test_one_video_per_week(monkeypatch):
    setup(monkeypatch)
    FakeYT.behaviour = {}
    tz = ZoneInfo("Asia/Seoul")
    slot1 = m.next_free_slot(m.parse_schedule("MON 08:00"), tz, set())
    # 채널에 첫 번째 월요일이 이미 수동 예약되어 있음
    FakeYT.scheduled = [m.to_rfc3339_utc(slot1)]
    publish = {}
    orig = FakeYT.upload

    def spy(self, path, mime, title, description, tags, cat, privacy, kids, publish_at=None):
        publish[title] = publish_at
        return orig(self, path, mime, title, description)

    monkeypatch.setattr(FakeYT, "upload", spy)
    monkeypatch.setattr(FakeDrive, "files", [vid(1), vid(2)])
    m._run(cfg(monkeypatch), FakeChat(), tz)
    w2 = slot1 + m.timedelta(days=7)
    w3 = slot1 + m.timedelta(days=14)
    assert publish == {"v1": m.to_rfc3339_utc(w2), "v2": m.to_rfc3339_utc(w3)}

    # 다음 실행: 시트에 기록된 예약도 반영해서 그다음 주로
    FakeYT.scheduled = []
    monkeypatch.setattr(FakeDrive, "files", [vid(1), vid(2), vid(3)])
    m._run(cfg(monkeypatch), FakeChat(), tz)
    assert publish["v3"] == m.to_rfc3339_utc(slot1)  # 비어 있는 첫 주를 채움
    FakeYT.scheduled = []


def test_thumbnail_and_folder_playlist(monkeypatch):
    setup(monkeypatch)
    FakeYT.behaviour, FakeYT.added, FakeYT.thumbs = {}, [], []
    FakeYT.playlists = {"보청기 이야기": "PLhear"}
    files = [vid(1), vid(2), vid(3)]
    files[0].folder_name = "보청기  이야기"      # 공백·대소문자 달라도 매칭
    files[0].thumbnail_file = {"id": "t1", "name": "v1.jpg", "mimeType": "image/jpeg", "parents": ["p"]}
    files[1].folder_name = "없는 폴더"            # 같은 이름 재생목록 없음 → 기본 재생목록
    monkeypatch.setattr(FakeDrive, "files", files)
    c = cfg(monkeypatch, YT_PLAYLIST_ID="PLdefault")
    chat = FakeChat()
    m._run(c, chat, ZoneInfo("Asia/Seoul"))
    assert FakeYT.added == [("YT_v1", "PLhear"), ("YT_v2", "PLdefault"), ("YT_v3", "PLdefault")]
    assert FakeYT.thumbs == [("YT_v1", b"img-t1", "image/jpeg")]
    assert any("썸네일 적용함" in t for t in FakeChat.msgs)
    thumb_col = {v[0]: v[HEADERS.index("thumbnail_file")] for v in FakeSheet.store.values()}
    assert thumb_col["f1"] == "v1.jpg"


def test_move_after_upload(monkeypatch):
    setup(monkeypatch)
    FakeYT.behaviour = {}
    FakeDrive.moved = []
    monkeypatch.setattr(FakeDrive, "files", [vid(1)])
    # DONE_FOLDER_ID 만 넣어도 기본으로 이동
    monkeypatch.delenv("AFTER_UPLOAD", raising=False)
    c = cfg(monkeypatch, DONE_FOLDER_ID="done")
    assert c.after_upload == "move"
    m._run(c, FakeChat(), ZoneInfo("Asia/Seoul"))
    assert FakeDrive.moved == [("v1.mp4", "done")]
    assert any("'v1' 폴더로 이동함" in t for t in FakeChat.msgs)

    # 이미 올렸지만 원래 폴더에 남아 있던 영상도 다음 실행에서 정리
    FakeDrive.moved = []
    m._run(c, FakeChat(), ZoneInfo("Asia/Seoul"))
    assert FakeDrive.moved == [("v1.mp4", "done")]


def test_move_without_subfolder(monkeypatch):
    setup(monkeypatch)
    FakeYT.behaviour = {}
    FakeDrive.moved = []
    monkeypatch.setattr(FakeDrive, "files", [vid(1)])
    c = cfg(monkeypatch, DONE_FOLDER_ID="shorts-done", DONE_SUBFOLDER="false")
    m._run(c, FakeChat(), ZoneInfo("Asia/Seoul"))
    assert FakeDrive.moved == [("v1.mp4", "shorts-done")]
    assert any("완료 폴더로 이동함" in t and "'" not in t.split("완료 폴더")[1][:3] for t in FakeChat.msgs)
