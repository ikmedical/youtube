from datetime import date, datetime
from zoneinfo import ZoneInfo

import naver.main as nm
from uploader.sheet import COL, HEADERS, Row, col_letter

TZ = ZoneInfo("Asia/Seoul")


def cfg(**kw):
    base = dict(sheet_id="s", sheet_tab="shorts", timezone="Asia/Seoul", mode="daily", reminder_time="08:00",
                weekly_day="MON", start_date="2026-12-12", description="#보청기", accounts=["A", "B"],
                max_wait_minutes=40, force=False, dry_run=False)
    base.update(kw)
    return nm.NaverConfig(**base)


def row(n, publish_at, status="success", nc="", **extra):
    r = Row(n, [""] * len(HEADERS))
    r.set("drive_file_id", f"id{n}")
    r.set("file_name", f"short{n}.mp4")
    r.set("title", f"제목{n}")
    r.set("status", status)
    r.set("youtube_video_id", f"yt{n}" if status == "success" else "")
    r.set("publish_at", publish_at)
    r.set("nc_status", nc)
    for k, v in extra.items():
        r.set(k, v)
    return r


def at(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)


def test_col_letter():
    assert col_letter(0) == "A" and col_letter(25) == "Z" and col_letter(26) == "AA"
    assert HEADERS[-5:] == nm.NC_FIELDS
    assert COL["ig_error"] == 23  # 기존 칸 위치 유지 (인스타 작업과 호환)


def test_daily_prefers_today_youtube_short():
    rows = [row(2, "2026-12-13 08:00"), row(3, "2026-12-14 08:00"), row(4, "2026-12-15 08:00")]
    items, due, _ = nm.plan(rows, cfg(), TZ, at("2026-12-14 07:30"))
    assert [i.row.row_number for i in items] == [3]
    assert due == at("2026-12-14 08:00")


def test_daily_else_earliest_and_skips_old_and_done():
    rows = [
        row(2, "2026-12-10 08:00"),  # 시작일 전
        row(3, "2026-12-13 08:00", nc="notified"),
        row(4, "2026-12-20 08:00"),
        row(5, "2026-12-18 08:00"),
        row(6, "", status="failed"),
    ]
    items, _, _ = nm.plan(rows, cfg(), TZ, at("2026-12-14 08:20"))
    assert [i.row.row_number for i in items] == [5]


def test_daily_waits_and_once_per_day():
    rows = [row(2, "2026-12-14 08:00")]
    assert nm.plan(rows, cfg(), TZ, at("2026-12-14 07:00"))[0] == []
    rows.append(row(3, "2026-12-15 08:00", nc="notified", nc_notified_at="2026-12-14 08:00:01"))
    assert nm.plan(rows, cfg(), TZ, at("2026-12-14 09:00"))[0] == []
    assert nm.plan(rows, cfg(force=True), TZ, at("2026-12-14 09:00"))[0]


def test_before_start_date():
    rows = [row(2, "2026-12-12 08:00")]
    assert nm.plan(rows, cfg(), TZ, at("2026-12-11 08:10"))[0] == []


def test_weekly_assigns_seven_days():
    rows = [row(n, f"2026-12-{12 + n}  08:00".replace("  ", " ")) for n in range(2, 12)]  # 12/14 ~ 12/23
    c = cfg(mode="weekly")
    assert nm.plan(rows, c, TZ, at("2026-12-15 08:10"))[0] == []  # 화요일
    items, _, _ = nm.plan(rows, c, TZ, at("2026-12-14 08:10"))  # 월요일
    assert [i.day for i in items][0] == date(2026, 12, 14) and len(items) == 7
    assert [i.row.row_number for i in items] == list(range(2, 9))
    text = nm.render(items, c)
    assert "12/14(월) 08:00" in text and "https://drive.google.com/file/d/id2/view" in text and "#보청기" in text


def test_weekly_continues_after_planned():
    rows = [row(2, "2026-12-14 08:00", nc="notified", nc_planned_date="2026-12-16"),
            row(3, "2026-12-20 08:00"), row(4, "2026-12-21 08:00")]
    items, _, _ = nm.plan(rows, cfg(mode="weekly"), TZ, at("2026-12-14 08:10"))
    assert [i.day for i in items] == [date(2026, 12, 17), date(2026, 12, 18)]


class FakeSheet:
    def __init__(self, rows):
        self.rows = rows
        self.saved = []

    def load(self):
        return {r.get("drive_file_id"): r for r in self.rows}

    def save_fields(self, r, names):
        self.saved.append((r.row_number, names, [r.get(n) for n in names]))


class FakeChat:
    def __init__(self):
        self.sent = []

    def send(self, text, mention=False):
        self.sent.append((text, mention))


def test_run_sends_and_records(monkeypatch):
    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return at("2026-12-14 07:50")

    monkeypatch.setattr(nm, "datetime", FakeDT)
    sheet = FakeSheet([row(2, "2026-12-14 08:00")])
    chat = FakeChat()
    slept = []
    assert nm._run(cfg(), chat, sheet=sheet, sleep=slept.append) == 0
    assert slept and 590 <= slept[0] <= 600
    assert "제목2" in chat.sent[0][0] and chat.sent[0][1]
    assert sheet.saved[0][0] == 2 and sheet.saved[0][2][:2] == ["notified", "2026-12-14"]


def test_manual_run_before_slot_does_not_block_daily():
    rows = [row(2, "2026-12-14 08:00", nc="success", nc_notified_at="2026-12-14 06:30:00"),
            row(3, "2026-12-15 08:00")]
    items, _, _ = nm.plan(rows, cfg(), TZ, at("2026-12-14 07:50"))
    assert [i.row.row_number for i in items] == [3]
