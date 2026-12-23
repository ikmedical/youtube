"""네이버 클립 크리에이터 PC 웹(clipcreators.naver.com) 브라우저 조작.

- 계정마다 따로 저장되는 브라우저 프로필(profiles/계정번호)을 쓴다. 로그인은 사람이 처음 한 번 직접.
- PC 에 깔린 Edge(기본) 또는 Chrome 을 화면에 띄워서 쓴다. (숨김 모드는 차단 위험이 더 큼)
- 단계마다 logs/ 에 화면 캡처를 남긴다.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime

log = logging.getLogger("pc_clip.browser")

HOME_URL = "https://clipcreators.naver.com/"
LOGIN_URL = "https://nid.naver.com/nidlogin.login?url=" + HOME_URL

# 업로드 시작 버튼 (화면에 보이는 글자). 위에서부터 차례로 시도
UPLOAD_ENTRY_TEXTS = ["동영상 업로드", "클립 업로드", "영상 업로드", "업로드", "만들기"]
# 최종 등록 버튼
SUBMIT_TEXTS = ["등록", "업로드", "게시", "발행", "완료", "올리기"]
TITLE_HINTS = ["제목"]
DESC_HINTS = ["설명", "내용", "본문", "소개"]


MAX_HASHTAGS = 5  # 클립 설명은 해시태그 5개까지만 받는다 (넘으면 입력 자체가 안 됨)
HASHTAG_RE = re.compile(r"(?<!\S)#[^\s#]+")


def limit_hashtags(text: str, limit: int = MAX_HASHTAGS) -> str:
    """해시태그를 앞에서부터 limit 개만 남기고 나머지는 지운다."""
    count = 0

    def keep(m):
        nonlocal count
        count += 1
        return m.group(0) if count <= limit else ""

    out = HASHTAG_RE.sub(keep, text)
    out = "\n".join(re.sub(r"[ \t]{2,}", " ", line).rstrip() for line in out.splitlines())
    return out.strip()


class ClipError(Exception):
    def __init__(self, msg: str, login_needed: bool = False):
        super().__init__(msg)
        self.login_needed = login_needed


class ClipBrowser:
    def __init__(self, base_dir: str, account_no: int, account_name: str, channel: str = "msedge",
                 slow_mo: int = 150):
        self.base_dir = base_dir
        self.no = account_no
        self.name = account_name
        self.channel = channel
        self.slow_mo = slow_mo
        self.profile = os.path.join(base_dir, "profiles", f"account{account_no}")
        self.log_dir = os.path.join(base_dir, "logs", datetime.now().strftime("%Y%m%d-%H%M%S") + f"-acc{account_no}")
        self._pw = None
        self.ctx = None
        self.page = None
        self._shot = 0

    # ---------- 시작/종료 ----------
    def __enter__(self):
        from playwright.sync_api import sync_playwright

        os.makedirs(self.profile, exist_ok=True)
        os.makedirs(self.log_dir, exist_ok=True)
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(
            self.profile,
            channel=self.channel,
            headless=False,
            slow_mo=self.slow_mo,
            viewport={"width": 1400, "height": 900},
            locale="ko-KR",
            timezone_id="Asia/Seoul",
            args=["--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
        )
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.set_default_timeout(30_000)
        return self

    def __exit__(self, *exc):
        try:
            if self.ctx:
                self.ctx.close()
        finally:
            if self._pw:
                self._pw.stop()

    # ---------- 기록 ----------
    def shot(self, label: str) -> str:
        self._shot += 1
        path = os.path.join(self.log_dir, f"{self._shot:02d}-{label}.png")
        try:
            self.page.screenshot(path=path, full_page=True)
        except Exception as e:  # noqa: BLE001
            log.warning("캡처 실패 %s: %s", label, e)
        return path

    def dump(self, label: str) -> None:
        """화면 구조(HTML, 입력칸·버튼 목록)를 저장. 업로드 화면이 바뀌었을 때 고치는 데 쓴다."""
        self.shot(label)
        try:
            with open(os.path.join(self.log_dir, f"{self._shot:02d}-{label}.html"), "w", encoding="utf-8") as f:
                f.write(self.page.content())
            els = self.page.evaluate(
                """() => [...document.querySelectorAll('input,textarea,button,a,[contenteditable=true],[role=button],select,label')]
                   .slice(0, 400).map(e => ({tag: e.tagName, type: e.type || '', id: e.id || '', name: e.name || '',
                     cls: (e.className && e.className.baseVal === undefined ? e.className : '').slice(0, 80),
                     ph: e.placeholder || e.getAttribute('aria-label') || '', text: (e.innerText || '').trim().slice(0, 60),
                     href: e.getAttribute('href') || '', accept: e.accept || '', visible: !!(e.offsetWidth || e.offsetHeight)}))"""
            )
            with open(os.path.join(self.log_dir, f"{self._shot:02d}-{label}.json"), "w", encoding="utf-8") as f:
                json.dump({"url": self.page.url, "frames": [fr.url for fr in self.page.frames], "elements": els},
                          f, ensure_ascii=False, indent=1)
        except Exception as e:  # noqa: BLE001
            log.warning("화면 저장 실패 %s: %s", label, e)

    # ---------- 로그인 ----------
    def goto(self, url: str, tries: int = 4) -> None:
        """네이버 화면이 잠깐 늦게 뜨는 경우가 있어, 시간 초과면 기다렸다가 몇 번 더 엽니다."""
        for i in range(1, tries + 1):
            try:
                self.page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                return
            except Exception as e:  # noqa: BLE001
                if i == tries or "Timeout" not in type(e).__name__ + str(e)[:50]:
                    raise
                log.warning("[%s] %s 열기 시간 초과 (%d/%d), %d초 뒤 다시 시도", self.name, url, i, tries, 30 * i)
                self.page.wait_for_timeout(30_000 * i)

    def is_logged_in(self) -> bool:
        self.goto(HOME_URL)
        self.page.wait_for_timeout(3000)
        if "nid.naver.com" in self.page.url:
            return False
        return "NID_AUT" in {c["name"] for c in self.ctx.cookies("https://naver.com")}

    def interactive_login(self, wait_minutes: int = 10) -> bool:
        """로그인 창을 띄우고 사람이 로그인할 때까지 기다린다."""
        self.goto(LOGIN_URL)
        print(f"\n[{self.name}] 열린 창에서 네이버에 로그인해 주세요. ('로그인 상태 유지'를 꼭 켜 주세요)")
        end = time.time() + wait_minutes * 60
        while time.time() < end:
            names = {c["name"] for c in self.ctx.cookies("https://naver.com")}
            if "NID_AUT" in names and "nid.naver.com" not in self.page.url:
                self.page.wait_for_timeout(2000)
                return True
            time.sleep(2)
        return False

    # ---------- 업로드 ----------
    def _click_text(self, texts: list[str], exact_first: bool = True) -> str | None:
        p = self.page
        for t in texts:
            for loc in (
                p.get_by_role("button", name=t, exact=exact_first),
                p.get_by_role("link", name=t, exact=exact_first),
                p.get_by_text(t, exact=True),
            ):
                try:
                    if loc.count() and loc.first.is_visible():
                        loc.first.click()
                        return t
                except Exception:  # noqa: BLE001
                    continue
        return None

    def _file_input(self):
        loc = self.page.locator("input[type=file]")
        for i in range(loc.count()):
            acc = (loc.nth(i).get_attribute("accept") or "").lower()
            if not acc or "video" in acc or "mp4" in acc:
                return loc.nth(i)
        return None

    def _field(self, hints: list[str], multiline: bool):
        p = self.page
        sels = ["textarea", "[contenteditable=true]"] if multiline else ["input[type=text]", "input:not([type])", "textarea"]
        for h in hints:
            for s in sels:
                for attr in ("placeholder", "aria-label", "title"):
                    loc = p.locator(f"{s}[{attr}*='{h}']")
                    if loc.count() and loc.first.is_visible():
                        return loc.first
            # 라벨 글자 옆 입력칸
            lab = p.get_by_label(re.compile(h))
            try:
                if lab.count() and lab.first.is_visible():
                    return lab.first
            except Exception:  # noqa: BLE001
                pass
        return None

    def open_upload_form(self, video_path: str) -> None:
        p = self.page
        if not self.is_logged_in():
            self.shot("login-needed")
            raise ClipError(f"[{self.name}] 네이버 로그인이 풀렸습니다. login 을 다시 실행해 로그인해 주세요.", login_needed=True)
        self.dump("home")
        inp = self._file_input()
        if inp is None:
            clicked = self._click_text(UPLOAD_ENTRY_TEXTS)
            log.info("업로드 시작 버튼: %s", clicked)
            p.wait_for_timeout(3000)
            self.dump("after-entry")
            inp = self._file_input()
            if inp is None:
                # 일부 메뉴는 한 번 더 고르는 단계가 있다
                clicked2 = self._click_text([t for t in UPLOAD_ENTRY_TEXTS if t != clicked])
                log.info("업로드 두 번째 버튼: %s", clicked2)
                p.wait_for_timeout(3000)
                self.dump("after-entry2")
                inp = self._file_input()
        if inp is None:
            # 파일 선택 창을 여는 버튼일 수 있다
            try:
                with p.expect_file_chooser(timeout=8000) as fc:
                    self._click_text(["파일 선택", "동영상 선택", "영상 선택", "파일 업로드", "업로드"])
                fc.value.set_files(video_path)
            except Exception as e:  # noqa: BLE001
                raise ClipError(f"[{self.name}] 업로드 화면에서 영상 넣는 곳을 찾지 못했습니다. ({e})")
        else:
            inp.set_input_files(video_path)
        log.info("영상 넣음, 입력 화면 대기")
        p.wait_for_timeout(5000)
        self.dump("form")

    # ---- 클립 크리에이터 업로드 화면 (2026-12 기준: 제목 칸 없음, 설명·커버·카테고리 필수) ----
    def fill(self, title: str, description: str) -> None:
        """설명 칸에 '제목 + 빈 줄 + 공통 설명'을 넣고, 실제로 들어갔는지 확인한다. (클립 업로드 화면에는 제목 칸이 없다)"""
        text = limit_hashtags(title if not description else f"{title}\n\n{description}")[:3000]
        loc = self.page.locator("textarea#content-description, textarea[name=description]")
        d = loc.first if loc.count() else self._field(DESC_HINTS + TITLE_HINTS, multiline=True)
        if d is None:
            self.dump("no-description")
            raise ClipError(f"[{self.name}] 설명 입력칸을 찾지 못했습니다.")
        for attempt in range(3):
            d.click()
            if attempt == 0:
                d.fill(text)
            else:  # 화면이 다시 그려지며 지워졌거나 fill 이 안 먹힌 경우: 키보드 입력으로
                d.press("Control+a")
                d.press("Delete")
                self.page.keyboard.insert_text(text)
            self.page.wait_for_timeout(1500)
            if len(d.input_value().strip()) >= min(10, len(text.strip())):
                self.shot("filled")
                return
            log.warning("설명이 비어 있어 다시 입력합니다 (%d)", attempt + 1)
        self.dump("description-empty")
        raise ClipError(f"[{self.name}] 설명을 입력하지 못했습니다.")

    def _covers_loading(self) -> bool:
        return bool(self.page.locator("[class*=coverSkeleton]").count())

    def wait_upload_done(self, timeout_s: int = 900) -> None:
        """커버 후보가 만들어지고 등록 버튼이 눌릴 수 있을 때까지 기다린다.

        오른쪽 '인코딩 중 0%' 카드는 등록 후에도 서버에서 계속 진행되므로 기다리지 않는다.
        """
        end = time.time() + timeout_s
        while time.time() < end:
            btn = self._submit_button()
            if not self._covers_loading() and btn is not None:
                self.page.wait_for_timeout(1500)
                return
            time.sleep(3)
        self.dump("upload-timeout")
        raise ClipError(f"[{self.name}] 영상 전송이 {timeout_s // 60}분 안에 끝나지 않았습니다.")

    def choose_cover(self) -> None:
        """자동으로 만들어진 커버 후보 중 첫 번째를 고른다."""
        strip = self.page.locator("[class*=coverStrip]").first
        cands = strip.locator(":scope > *:not(input):not([class*=coverUploadBtn])")
        n = cands.count()
        if not n:
            log.warning("커버 후보가 없습니다.")
            return
        sel = strip.locator("[class*=elected], [class*=ctive], [aria-pressed=true], [aria-checked=true]")
        if sel.count():
            log.info("커버가 이미 선택돼 있습니다.")
            return
        cands.first.click()
        self.page.wait_for_timeout(800)

    def _open_dropdown(self, which: str) -> list[str]:
        btn = self.page.locator(f"button[class*=dropdown{which}]").first
        btn.click()
        self.page.wait_for_timeout(800)
        opts = self.page.locator("[role=option], [role=menuitem], [class*=dropdownMenu] li, [class*=dropdownMenu] button, "
                                 "[class*=dropdownList] li, [class*=dropdownList] button, [class*=option]")
        names = []
        for i in range(min(opts.count(), 80)):
            o = opts.nth(i)
            try:
                if o.is_visible():
                    t = o.inner_text().strip()
                    if t and t not in names:
                        names.append(t)
            except Exception:  # noqa: BLE001
                pass
        return names

    def _pick(self, which: str, wanted: str) -> None:
        names = self._open_dropdown(which)
        label = "1차" if which == "Primary" else "2차"
        with open(os.path.join(self.log_dir, f"category-{which}.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(names))
        log.info("%s 카테고리 목록: %s", label, " / ".join(names))
        if not wanted:
            self.shot(f"category-{which}")
            raise ClipError(f"[{self.name}] config.env 에 NAVER_CATEGORY{1 if which == 'Primary' else 2} 를 넣어 주세요. "
                            f"{label} 목록: {', '.join(names)}")
        opt = self.page.get_by_role("option", name=wanted, exact=True)
        if not opt.count():
            opt = self.page.get_by_text(wanted, exact=True)
        vis = [opt.nth(i) for i in range(opt.count()) if opt.nth(i).is_visible()]
        if not vis:
            # 정확히 같은 이름이 없으면 이름에 포함된 것 (예: '건강' → '건강·의학')
            near = [n for n in names if wanted in n]
            if near:
                o = self.page.get_by_text(near[0], exact=True)
                vis = [o.nth(i) for i in range(o.count()) if o.nth(i).is_visible()]
        if not vis:
            self.shot(f"category-{which}")
            raise ClipError(f"[{self.name}] {label} 카테고리 '{wanted}' 가 없습니다. 목록: {', '.join(names)}")
        # 위쪽 고정 머리글이 가려 클릭이 막히는 경우가 있어 요소에 직접 클릭 이벤트를 보낸다
        vis[-1].evaluate("e => e.click()")
        self.page.wait_for_timeout(800)

    def _category_chosen(self) -> bool:
        b = self.page.locator("button[class*=dropdownPrimary]").first
        try:
            return "1차 카테고리" not in b.inner_text()
        except Exception:  # noqa: BLE001
            return False

    def choose_category(self, cat1: str, cat2: str) -> None:
        if self._category_chosen():
            log.info("카테고리가 이미 선택돼 있습니다.")
            return
        # 화면이 추천해 주는 '건강, 의학 > 건강, 의학' 같은 칩이 원하는 카테고리면 그걸 누른다
        chip = self.page.get_by_text(re.compile(rf"{re.escape(cat1)}.*>.*{re.escape(cat2)}"))
        for i in range(chip.count()):
            c = chip.nth(i)
            try:
                if c.is_visible() and len(c.inner_text().strip()) <= 40:  # 큰 영역(부모 칸)은 누르지 않음
                    c.click()
                    self.page.wait_for_timeout(1000)
                    if self._category_chosen():
                        log.info("추천 카테고리 선택: %s", c.inner_text().strip())
                        return
            except Exception:  # noqa: BLE001
                continue
        last = None
        for attempt in range(3):
            try:
                self.page.keyboard.press("Escape")
                self._pick("Primary", cat1)
                sec = self.page.locator("button[class*=dropdownSecondary]").first
                if sec.count() and sec.is_enabled():
                    self._pick("Secondary", cat2)
                if self._category_chosen():
                    return
            except ClipError as e:
                last = e
            self.page.wait_for_timeout(2000)
        raise last or ClipError(f"[{self.name}] 카테고리를 고르지 못했습니다.")

    # ---- 정보 태그 > 장소 (네이버 플레이스 '클립' 탭에 노출되려면 필요) ----
    def _visible(self, loc):
        return [loc.nth(i) for i in range(min(loc.count(), 30)) if loc.nth(i).is_visible()]

    def add_place(self, query: str) -> bool:
        """'장소' 태그 버튼 → 검색 → 이름이 맞는 첫 결과 선택. 실패해도 업로드는 계속한다(False 반환)."""
        if not query:
            return False
        p = self.page
        try:
            btn = p.locator("button[class*=tagBtn]", has_text="장소")
            vis = self._visible(btn)
            if not vis:
                vis = self._visible(p.get_by_role("button", name="장소", exact=True))
            if not vis:
                raise ClipError("'장소' 버튼을 찾지 못했습니다.")
            vis[0].evaluate("e => e.click()")
            p.wait_for_timeout(2000)
            self.dump("place-open")
            scope = p.get_by_role("dialog").last if p.get_by_role("dialog").count() else p
            inputs = self._visible(scope.locator("input[type=search], input[type=text], input:not([type])"))
            if not inputs:
                raise ClipError("장소 검색칸을 찾지 못했습니다.")
            box = inputs[-1]
            box.click()
            box.fill(query)
            box.press("Enter")
            p.wait_for_timeout(3000)
            self.dump("place-search")
            # 검색어 핵심 단어(마지막 단어, 예: '청주중앙점')가 들어간 결과를 고른다
            key = query.split()[-1]
            results = [r for r in self._visible(scope.get_by_text(key)) if len(r.inner_text().strip()) <= 60]
            results = [r for r in results if r.evaluate("e => !(e.tagName === 'INPUT' || e.closest('input'))")]
            if not results:
                raise ClipError(f"'{query}' 검색 결과가 없습니다.")
            # 결과 카드 안의 '선택' 버튼이 있으면 그걸, 없으면 결과 자체를 누른다
            results[0].evaluate("""e => {
                let n = e;
                for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
                    const b = [...n.querySelectorAll('button')].find(x => x.innerText.trim() === '선택');
                    if (b) { b.click(); return; }
                }
                (e.closest('button,li,[role=option],[role=button],label') || e).click();
            }""")
            p.wait_for_timeout(1500)
            # 방문 기록이 있는 플레이스는 '방문 인증' 창이 뜬다 → 인증 없이 태그
            skip = self._visible(p.get_by_role("button", name="인증없이 태그하기"))
            if skip:
                skip[-1].evaluate("e => e.click()")
                p.wait_for_timeout(1500)
            # 확인/추가 버튼이 있는 경우
            for t in ("확인", "추가", "완료", "등록"):
                b = self._visible(scope.get_by_role("button", name=t, exact=True))
                if b:
                    b[-1].evaluate("e => e.click()")
                    p.wait_for_timeout(1500)
                    break
            self.dump("place-done")
            # 장소 창이 아직 열려 있으면 실패로 보고 닫는다 (다음 단계 클릭이 막히지 않게)
            if self._visible(p.get_by_role("button", name="인증없이 태그하기")) or (
                    p.get_by_role("dialog").count() and p.get_by_role("dialog").last.is_visible()):
                raise ClipError("장소 창이 닫히지 않았습니다.")
            log.info("[%s] 장소 태그: %s", self.name, query)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("[%s] 장소 태그 실패 (%s) - 장소 없이 계속합니다.", self.name, e)
            self.dump("place-failed")
            for _ in range(3):
                try:
                    close = self._visible(p.locator("[role=dialog] button[aria-label*=닫기]"))
                    if close:
                        close[-1].evaluate("e => e.click()")
                    else:
                        p.keyboard.press("Escape")
                    p.wait_for_timeout(800)
                except Exception:  # noqa: BLE001
                    pass
            return False

    def ready_to_submit(self) -> None:
        d = self.page.locator("textarea#content-description, textarea[name=description]")
        if d.count() and len(d.first.input_value().strip()) < 10:
            self.dump("description-empty")
            raise ClipError(f"[{self.name}] 등록 직전에 설명이 비어 있습니다.")
        btn = self._submit_button()
        if btn is None or not btn.is_enabled():
            self.dump("submit-disabled")
            raise ClipError(f"[{self.name}] 필수 항목이 비어 등록 버튼이 눌리지 않습니다. logs 캡처를 확인해 주세요.")
        self.shot("ready")

    def _submit_button(self):
        p = self.page
        for t in SUBMIT_TEXTS:
            loc = p.get_by_role("button", name=t, exact=True)
            n = loc.count()
            for i in range(n - 1, -1, -1):  # 화면 아래쪽(마지막) 버튼이 보통 최종 등록
                if loc.nth(i).is_visible():
                    return loc.nth(i)
        return None

    def submit(self) -> str:
        p = self.page
        btn = self._submit_button()
        if btn is None:
            self.dump("no-submit")
            raise ClipError(f"[{self.name}] 등록 버튼을 찾지 못했습니다.")
        before = p.url
        btn.click()
        p.wait_for_timeout(3000)
        # 확인 창(dialog)이 한 번 더 뜨는 경우에만 그 안의 버튼을 누른다 (같은 등록 버튼을 두 번 누르지 않게)
        for dlg in (p.get_by_role("dialog"), p.get_by_role("alertdialog")):
            try:
                if dlg.count() and dlg.last.is_visible():
                    for t in ("확인", "등록", "게시", "업로드"):
                        b = dlg.last.get_by_role("button", name=t, exact=True)
                        if b.count() and b.first.is_visible():
                            b.first.click()
                            break
                    break
            except Exception:  # noqa: BLE001
                continue
        p.wait_for_timeout(8000)
        self.dump("after-submit")
        err = p.get_by_text(re.compile(r"실패|오류|다시 시도")).count()
        if err:
            raise ClipError(f"[{self.name}] 등록 후 오류 문구가 보입니다. logs 캡처를 확인해 주세요.")
        return self.profile_url()

    def profile_url(self) -> str:
        """이 계정의 클립 채널 주소 (예: https://clip.naver.com/@아이디)"""
        try:
            m = re.search(r"https://clip\.naver\.com/@[\w.\-]+", self.page.content())
            return m.group(0) if m else ""
        except Exception:  # noqa: BLE001
            return ""
