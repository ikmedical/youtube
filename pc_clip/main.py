"""네이버 클립 PC 자동 업로드 프로그램 (Windows 작업 스케줄러로 매일 실행).

사용법 (naver-clip 폴더에서, 보통은 .bat 파일을 더블클릭)
  python -m pc_clip.main login 1          계정1 로그인 (처음 한 번, 사람이 직접)
  python -m pc_clip.main probe 1 [영상]    업로드 화면 구조 저장 (등록은 안 누름)
  python -m pc_clip.main run              매일 실행: 시트에서 오늘 숏츠를 골라 두 계정에 업로드
  python -m pc_clip.main run --test 파일이름 [--accounts 1] [--no-submit]
  python -m pc_clip.main google-setup client_secret.json   구글 시트·드라이브 연결 (처음 한 번)

고르는 규칙은 인스타·알림 작업과 같다 (naver/main.py 의 plan). 시트 `shorts` 탭 nc_* 칸에 결과를 기록한다.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import time
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config.env")
TITLE_LIMIT = 100

log = logging.getLogger("pc_clip")


def load_config(path: str = CONFIG_PATH) -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            if v and not os.environ.get(k):
                os.environ[k] = v


def set_config_values(values: dict[str, str], path: str = CONFIG_PATH) -> None:
    lines = open(path, encoding="utf-8-sig").read().splitlines() if os.path.exists(path) else []
    done = set()
    for i, line in enumerate(lines):
        k = line.split("=", 1)[0].strip()
        if k in values and not line.lstrip().startswith("#"):
            lines[i] = f"{k}={values[k]}"
            done.add(k)
    lines += [f"{k}={v}" for k, v in values.items() if k not in done]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


DEFAULT_ACCOUNTS = "청주중앙포낙,서초포낙"
# 계정별로 '장소' 태그에 검색할 네이버 플레이스 이름 (NAVER_PLACES 로 바꿀 수 있음, 쉼표 구분)
DEFAULT_PLACES = "포낙보청기 청주중앙점,포낙보청기 서초점"


def places() -> list[str]:
    raw = os.environ.get("NAVER_PLACES", "").strip() or DEFAULT_PLACES
    return [a.strip() for a in raw.split(",")]  # login1 = 청주중앙포낙(@cjphonak), login2 = 서초포낙(@seochophonak_)


def accounts() -> list[str]:
    raw = os.environ.get("NAVER_ACCOUNTS", "").strip()
    if not raw or raw.replace(" ", "") == "계정1,계정2":  # 설정 예시 그대로면 기본 별칭
        raw = DEFAULT_ACCOUNTS
    return [a.strip() for a in raw.split(",") if a.strip()]


def browser_channel() -> str:
    return os.environ.get("NAVER_BROWSER", "msedge").strip() or "msedge"


# ---------------- 명령 ----------------
def cmd_login(no: int) -> int:
    from .browser import ClipBrowser

    name = accounts()[no - 1]
    with ClipBrowser(BASE_DIR, no, name, browser_channel(), slow_mo=0) as b:
        if b.is_logged_in():
            print(f"[{name}] 이미 로그인돼 있습니다.")
            return 0
        ok = b.interactive_login()
        print(f"[{name}] 로그인 {'완료' if ok else '확인 실패 (10분 초과)'}")
        return 0 if ok else 1


def cmd_probe(no: int, video: str | None) -> int:
    from .browser import ClipBrowser

    name = accounts()[no - 1]
    with ClipBrowser(BASE_DIR, no, name, browser_channel()) as b:
        if not b.is_logged_in():
            print(f"[{name}] 로그인이 필요합니다. login 을 먼저 실행해 주세요.")
            return 1
        if video:
            b.open_upload_form(video)
            try:
                b.fill("테스트 (등록 안 함)", "테스트 설명")
                b.wait_upload_done()
                b.choose_cover()
                b.choose_category(os.environ.get("NAVER_CATEGORY1", "건강"), os.environ.get("NAVER_CATEGORY2", "의학"))
            except Exception as e:  # noqa: BLE001
                print("확인 실패:", e)
            b.dump("probe-filled")
        else:
            b.dump("home")
            b._click_text(__import__("pc_clip.browser", fromlist=["x"]).UPLOAD_ENTRY_TEXTS)
            b.page.wait_for_timeout(4000)
            b.dump("after-entry")
        print("화면 기록 저장:", b.log_dir)
    return 0


def _naver_cfg(force: bool, dry_run: bool):
    from naver.main import NaverConfig

    os.environ.setdefault("NAVER_REMINDER_TIME", os.environ.get("NAVER_UPLOAD_TIME", "12:00"))
    os.environ.setdefault("NAVER_MAX_WAIT_MINUTES", "30")
    os.environ["NAVER_REMINDER_MODE"] = "daily"
    cfg = NaverConfig.from_env()
    cfg.force = force
    cfg.dry_run = dry_run
    cfg.accounts = accounts()
    # 여러 줄 설명은 description.txt (메모장으로 편집)에 넣는 게 편하다. 내용이 있으면 NAVER_DESCRIPTION 보다 우선
    desc_path = os.path.join(BASE_DIR, "description.txt")
    if os.path.exists(desc_path):
        text = open(desc_path, encoding="utf-8-sig").read().strip()
        if text:
            cfg.description = text
    log.info("설명 문구: %s", (cfg.description[:40] + "…") if cfg.description else "(없음 - 제목만 들어감)")
    cfg.validate()
    return cfg


def cmd_run(test: str | None, only: list[int] | None, no_submit: bool, now_flag: bool, dry_run: bool) -> int:
    from naver.main import NC_FIELDS, Item, plan
    from uploader.chat import Chat
    from uploader.config import Config as GoogleConfig
    from uploader.drive import Drive
    from uploader.google_auth import drive_credentials
    from uploader.sheet import Sheet

    from .browser import ClipBrowser, ClipError

    os.environ.setdefault("RUN_LABEL", "네이버 클립")
    chat = Chat(os.environ.get("GOOGLE_CHAT_WEBHOOK_URL"))
    cfg = _naver_cfg(force=bool(test) or now_flag, dry_run=dry_run)
    tz = ZoneInfo(cfg.timezone)
    gcfg = GoogleConfig.from_env()
    dcreds = drive_credentials(gcfg)
    sheet = Sheet(dcreds, cfg.sheet_id, cfg.sheet_tab)
    sheet.ensure_ready()
    rows = list(sheet.load().values())
    now = datetime.now(tz)

    if test:
        stem = os.path.splitext(test)[0]
        match = [r for r in rows if test in (r.get("drive_file_id"), r.get("file_name"))
                 or os.path.splitext(r.get("file_name"))[0] == stem]
        if not match:
            print(f"시트 shorts 탭에서 '{test}' 를 찾지 못했습니다.")
            return 1
        items, due = [Item(now.date(), match[0], now)], now
    else:
        items, due, reason = plan(rows, cfg, tz, now)
        log.info("시트 %d행, 오늘 대상 %d개 (%s)", len(rows), len(items), reason)
        if not items:
            return 0
    it = items[0]
    r = it.row
    title = (r.get("title") or os.path.splitext(r.get("file_name"))[0])[:TITLE_LIMIT]
    names = accounts()
    targets = [i for i in range(1, len(names) + 1) if not only or i in only]
    done = [a.strip() for a in r.get("nc_accounts").split(",") if a.strip()]
    targets = [i for i in targets if names[i - 1] not in done]
    log.info("대상: %s → %s (게시 %s)", r.get("file_name"), ", ".join(names[i - 1] for i in targets), due.strftime("%H:%M"))
    if dry_run or not targets:
        return 0

    if not no_submit:
        r.set("nc_status", "uploading")
        r.set("nc_planned_date", it.day.isoformat())
        r.set("nc_notified_at", now.strftime("%Y-%m-%d %H:%M:%S"))
        r.set("nc_error", "")
        sheet.save_fields(r, NC_FIELDS)

    tmpdir = tempfile.mkdtemp(prefix="clip-")
    # 파일 이름에 ? : 같은 윈도우에서 못 쓰는 글자가 있을 수 있어 임시 파일은 고정 이름으로
    path = os.path.join(tmpdir, "clip" + (os.path.splitext(r.get("file_name"))[1] or ".mp4"))
    errors: list[str] = []
    links: dict[str, str] = {}
    place_warn: list[str] = []
    login_needed = False
    try:
        Drive(dcreds).download(r.get("drive_file_id"), path)
        for no in targets:
            name = names[no - 1]
            try:
                with ClipBrowser(BASE_DIR, no, name, browser_channel()) as b:
                    b.open_upload_form(path)
                    b.wait_upload_done()
                    b.choose_cover()
                    b.choose_category(os.environ.get("NAVER_CATEGORY1", "건강"), os.environ.get("NAVER_CATEGORY2", "의학"))
                    pl = places()
                    if no - 1 < len(pl) and pl[no - 1] and not b.add_place(pl[no - 1]):
                        place_warn.append(f"{name}: 장소 태그 실패 ({pl[no - 1]})")
                    b.fill(title, cfg.description)  # 커버·카테고리·장소 뒤에 넣어야 화면이 다시 그려져도 지워지지 않음
                    b.ready_to_submit()
                    wait_s = (due - datetime.now(tz)).total_seconds()
                    if wait_s > 0:
                        log.info("[%s] 준비 완료. %s 까지 %d분 대기", name, due.strftime("%H:%M"), int(wait_s // 60) + 1)
                        time.sleep(wait_s)
                    if no_submit:
                        b.dump("no-submit-ready")
                        log.info("[%s] --no-submit: 등록 버튼은 누르지 않았습니다. (%s)", name, b.log_dir)
                        continue
                    url = b.submit()
                links[name] = url
                done.append(name)
                r.set("nc_accounts", ",".join(done))
                sheet.save_fields(r, NC_FIELDS)
                log.info("✔ [%s] 업로드 완료 %s", name, url)
            except Exception as e:  # noqa: BLE001
                log.error("✘ [%s] 실패\n%s", name, traceback.format_exc())
                errors.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
                login_needed |= isinstance(e, ClipError) and e.login_needed
    except Exception as e:  # noqa: BLE001
        log.error("실패\n%s", traceback.format_exc())
        errors.append(f"{type(e).__name__}: {str(e)[:300]}")
    finally:
        try:
            os.remove(path)
            os.rmdir(tmpdir)
        except OSError:
            pass

    if no_submit:
        if errors:
            print("\n".join(errors))
        return 1 if errors else 0
    all_done = all(n in done for n in names if not only or names.index(n) + 1 in only)
    r.set("nc_status", "success" if all_done and not errors else ("partial" if done else "failed"))
    r.set("nc_error", " | ".join(errors)[:450])
    sheet.save_fields(r, NC_FIELDS)
    if errors:
        hint = "\n로그인이 풀렸습니다. PC 의 naver-clip 폴더에서 login 파일을 실행해 다시 로그인해 주세요." if login_needed else ""
        ok = "".join(f"\n✔ {n}: {links.get(n, '')}" for n in links)
        chat.send(f"❌ *네이버 클립 업로드 실패*\n{title}{ok}\n" + "\n".join(errors) + hint
                  + "\n내일 같은 시각에 남은 계정을 다시 시도합니다.", mention=True)
        return 1
    lines = [f"• {n}" + (f": {links[n]}" if links.get(n) else "") for n in done if n in links]
    warn = ("\n⚠️ " + " / ".join(place_warn)) if place_warn else ""
    chat.send(f"{title}\n네이버 클립 업로드 완료\n" + "\n".join(lines) + warn)
    return 0


def cmd_google_setup(client_secret: str) -> int:
    import json

    from google_auth_oauthlib.flow import InstalledAppFlow

    from uploader.google_auth import DRIVE_SCOPES

    info = json.load(open(client_secret, encoding="utf-8"))
    info = info.get("installed") or info.get("web") or info
    flow = InstalledAppFlow.from_client_secrets_file(client_secret, scopes=DRIVE_SCOPES)
    print("브라우저가 열리면 공유 드라이브와 관리 시트를 볼 수 있는 구글 계정으로 로그인해 주세요.")
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    set_config_values({
        "GOOGLE_CLIENT_ID": info["client_id"],
        "GOOGLE_CLIENT_SECRET": info["client_secret"],
        "DRIVE_REFRESH_TOKEN": creds.refresh_token,
    })
    print("config.env 에 저장했습니다.")
    return 0


def main(argv: list[str] | None = None) -> int:
    os.chdir(BASE_DIR)
    os.makedirs(os.path.join(BASE_DIR, "logs"), exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(os.path.join(BASE_DIR, "logs", "run.log"), encoding="utf-8")],
    )
    load_config()
    p = argparse.ArgumentParser(prog="pc_clip")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("login")
    s.add_argument("account", type=int)
    s = sub.add_parser("probe")
    s.add_argument("account", type=int)
    s.add_argument("video", nargs="?")
    s = sub.add_parser("run")
    s.add_argument("--test", help="시트의 파일 이름(또는 drive_file_id). 지금 바로 이 숏츠를 올림")
    s.add_argument("--accounts", help="올릴 계정 번호, 예) 1 또는 1,2")
    s.add_argument("--no-submit", action="store_true", help="입력까지만 하고 등록은 누르지 않음")
    s.add_argument("--now", action="store_true", help="12시를 기다리지 않고 지금 실행")
    s.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("google-setup")
    s.add_argument("client_secret")
    a = p.parse_args(argv)
    try:
        if a.cmd == "login":
            return cmd_login(a.account)
        if a.cmd == "probe":
            return cmd_probe(a.account, a.video)
        if a.cmd == "google-setup":
            return cmd_google_setup(a.client_secret)
        only = [int(x) for x in a.accounts.split(",")] if a.accounts else None
        return cmd_run(a.test, only, a.no_submit, a.now, a.dry_run)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        log.error("치명적 오류\n%s", traceback.format_exc())
        try:
            from uploader.chat import Chat

            Chat(os.environ.get("GOOGLE_CHAT_WEBHOOK_URL")).send(
                f"❌ *네이버 클립 PC 프로그램 오류*\n`{type(e).__name__}: {str(e)[:300]}`", mention=True)
        except Exception:  # noqa: BLE001
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
