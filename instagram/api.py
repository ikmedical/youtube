"""Instagram Graph API 로 릴스를 게시한다.

두 가지 연결 방식을 지원한다.
- graph.facebook.com (기본): 통합 로그인 / 비즈니스용 Facebook 로그인, 시스템 사용자 토큰(만료 없음).
  영상 파일을 rupload.facebook.com 으로 직접 업로드(resumable)할 수 있다.
- graph.instagram.com: Instagram 로그인 방식(60일 토큰). 공개 URL(video_url)만 받으므로
  temp_host.py 가 영상을 잠깐 공개 URL 로 올려 두고 처리가 끝나면 바로 지운다.

흐름: 컨테이너 생성 → (업로드) → 처리 완료(FINISHED) 대기 → media_publish
API 자체에는 예약 게시 기능이 없어, 예약 시각에 이 작업이 직접 media_publish 를 호출한다.
"""
from __future__ import annotations

import logging
import os
import time

import requests

log = logging.getLogger(__name__)

GRAPH = "https://graph.instagram.com"  # 토큰 연장용 (Instagram 로그인 방식)
RUPLOAD = "https://rupload.facebook.com/ig-api-upload"


class InstagramError(RuntimeError):
    def __init__(self, message: str, code: int | None = None, subcode: int | None = None):
        super().__init__(message)
        self.code = code
        self.subcode = subcode

    @property
    def token_problem(self) -> bool:
        """토큰 만료·무효(190) 또는 권한 부족(10, 200번대)"""
        return self.code == 190 or self.code == 10 or (self.code is not None and 200 <= self.code < 300)


class Instagram:
    def __init__(self, access_token: str, api_version: str = "v23.0", host: str = "graph.facebook.com",
                 ig_user_id: str | None = None, session: requests.Session | None = None):
        self.token = access_token
        self.version = api_version
        self.host = host.replace("https://", "").strip("/")
        self.base = f"https://{self.host}/{api_version}"
        self.http = session or requests.Session()
        self._user_id: str | None = ig_user_id or None
        self.username: str | None = None

    # ---------- 공통 ----------
    def _call(self, method: str, path: str, **params) -> dict:
        params["access_token"] = self.token
        url = f"{self.base}/{path.lstrip('/')}"
        for attempt in range(3):
            try:
                if method == "GET":
                    r = self.http.get(url, params=params, timeout=60)
                else:
                    r = self.http.post(url, data=params, timeout=120)
            except requests.RequestException as e:
                if attempt == 2:
                    raise InstagramError(f"네트워크 오류: {e}") from e
                time.sleep(5 * (attempt + 1))
                continue
            try:
                data = r.json()
            except ValueError:
                data = {}
            if r.status_code < 300 and "error" not in data:
                return data
            err = data.get("error") or {}
            transient = err.get("is_transient") or r.status_code >= 500
            msg = err.get("error_user_msg") or err.get("message") or r.text[:300]
            if transient and attempt < 2:
                log.warning("Instagram 일시 오류, 재시도: %s", msg)
                time.sleep(10 * (attempt + 1))
                continue
            raise InstagramError(msg, err.get("code"), err.get("error_subcode"))
        raise InstagramError("알 수 없는 오류")

    # ---------- 계정 ----------
    def user_id(self) -> str:
        """인스타그램 프로페셔널 계정 ID. IG_USER_ID 가 없으면 토큰으로 찾아본다."""
        if self._user_id is None:
            if "graph.instagram.com" in self.host:
                me = self._call("GET", "me", fields="user_id,username")
                self._user_id = str(me.get("user_id") or me["id"])
                self.username = me.get("username")
            else:
                found = self.find_accounts()
                if len(found) == 1:
                    self._user_id, self.username = found[0]
                elif not found:
                    raise InstagramError(
                        "토큰으로 인스타그램 계정 ID 를 찾지 못했습니다. IG_USER_ID 를 설정해 주세요 (docs/SETUP.md 참고)."
                    )
                else:
                    names = ", ".join(f"@{u} = {i}" for i, u in found)
                    raise InstagramError(f"인스타그램 계정이 여러 개입니다. IG_USER_ID 에 하나를 넣어 주세요: {names}")
        if self.username is None:
            try:
                self.username = self._call("GET", self._user_id, fields="username").get("username")
            except InstagramError as e:
                if e.token_problem:
                    raise
                raise InstagramError(f"IG_USER_ID {self._user_id} 를 읽지 못했습니다(ID 가 틀렸거나 토큰에 이 계정 권한이 없음): {e}") from e
        return self._user_id

    def find_accounts(self) -> list[tuple[str, str]]:
        """시스템 사용자 토큰으로 접근 가능한 인스타그램 계정 [(ID, username)]"""
        ids: dict[str, str] = {}

        def add(item: dict) -> None:
            if item and item.get("id"):
                ids.setdefault(str(item["id"]), item.get("username", ""))

        def try_call(path: str, **params) -> dict:
            try:
                return self._call("GET", path, **params)
            except InstagramError as e:
                if e.code == 190:
                    raise
                log.info("계정 찾기: %s 조회 안 됨 (%s)", path, e)
                return {}

        # 통합 로그인 시스템 사용자 토큰: 시스템 사용자에게 할당된 인스타 계정
        for item in try_call("me/assigned_instagram_accounts", fields="id,username").get("data", []):
            add(item)
        # 토큰 권한이 걸린 대상 ID (granular_scopes.target_ids)
        if not ids:
            dbg = try_call("debug_token", input_token=self.token).get("data", {})
            for gs in dbg.get("granular_scopes", []):
                if gs.get("scope", "").startswith("instagram"):
                    for t in gs.get("target_ids", []):
                        ids.setdefault(str(t), "")
        for page in try_call("me/accounts", fields="instagram_business_account{id,username}").get("data", []):
            add(page.get("instagram_business_account"))
        if not ids:
            for biz in try_call("me/businesses", fields="id").get("data", []):
                for edge in ("owned_instagram_accounts", "instagram_accounts"):
                    for item in try_call(f"{biz['id']}/{edge}", fields="id,username").get("data", []):
                        add(item)
        # 실제로 게시 가능한 계정(IG User 노드로 읽히는 ID)만 남긴다
        ok: list[tuple[str, str]] = []
        for i, u in ids.items():
            info = try_call(i, fields="id,username")
            if info.get("id"):
                ok.append((str(info["id"]), info.get("username") or u))
        log.info("토큰으로 찾은 인스타그램 계정: %s", ", ".join(f"@{u} ({i})" for i, u in ok) or "(없음)")
        return ok

    def diagnose(self) -> str:
        """계정을 못 찾을 때 원인 파악용: 토큰 주인과 허용된 권한 (토큰 값은 남기지 않음)"""
        out = []
        try:
            me = self._call("GET", "me", fields="id,name")
            out.append(f"토큰 주인: {me.get('name', '?')} (ID {me.get('id', '?')})")
        except InstagramError as e:
            out.append(f"토큰 주인 조회 실패: {e}")
        try:
            perms = self._call("GET", "me/permissions").get("data", [])
            granted = sorted(p["permission"] for p in perms if p.get("status") == "granted")
            out.append("허용된 권한: " + (", ".join(granted) or "(없음)"))
            missing = [p for p in ("instagram_basic", "instagram_content_publish") if p not in granted]
            if missing:
                out.append("⚠️ 빠진 권한: " + ", ".join(missing))
        except InstagramError as e:
            out.append(f"권한 조회 실패: {e}")
        return " / ".join(out)

    def publishing_quota(self) -> tuple[int, int] | None:
        """(최근 24시간 게시 수, 한도). 조회 실패 시 None"""
        try:
            data = self._call("GET", f"{self.user_id()}/content_publishing_limit", fields="quota_usage,config")
            item = (data.get("data") or [{}])[0]
            return int(item.get("quota_usage", 0)), int((item.get("config") or {}).get("quota_total", 0))
        except (InstagramError, ValueError, KeyError) as e:
            log.warning("게시 한도 조회 실패: %s", e)
            return None

    # ---------- 릴스 ----------
    def create_reel(self, video_url: str, caption: str, share_to_feed: bool = True,
                    thumb_offset_ms: int | None = None) -> str:
        params = {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
        }
        if thumb_offset_ms is not None:
            params["thumb_offset"] = str(thumb_offset_ms)
        return str(self._call("POST", f"{self.user_id()}/media", **params)["id"])

    def create_reel_resumable(self, caption: str, share_to_feed: bool = True,
                              thumb_offset_ms: int | None = None) -> str:
        """직접 업로드용 컨테이너 (graph.facebook.com 전용)"""
        params = {
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
        }
        if thumb_offset_ms is not None:
            params["thumb_offset"] = str(thumb_offset_ms)
        return str(self._call("POST", f"{self.user_id()}/media", **params)["id"])

    def upload_file(self, container_id: str, path: str) -> None:
        size = os.path.getsize(path)
        url = f"{RUPLOAD}/{self.version}/{container_id}"
        last = ""
        for attempt in range(3):
            try:
                with open(path, "rb") as fh:
                    r = self.http.post(
                        url,
                        data=fh,
                        headers={"Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(size)},
                        timeout=1800,
                    )
            except requests.RequestException as e:
                last = f"네트워크 오류: {e}"
                time.sleep(10 * (attempt + 1))
                continue
            try:
                data = r.json()
            except ValueError:
                data = {}
            if r.status_code < 300 and data.get("success", True) and "error" not in data:
                log.info("영상 업로드 완료 (%.1fMB)", size / 1024 / 1024)
                return
            err = data.get("debug_info") or data.get("error") or {}
            last = (err.get("message") if isinstance(err, dict) else str(err)) or r.text[:300]
            if r.status_code < 500:
                break
            time.sleep(10 * (attempt + 1))
        raise InstagramError(f"영상 직접 업로드 실패: {last}")

    def container_status(self, container_id: str) -> tuple[str, str]:
        data = self._call("GET", container_id, fields="status_code,status")
        return data.get("status_code", ""), data.get("status", "")

    def wait_until_ready(self, container_id: str, timeout_s: int = 900, interval_s: int = 20,
                         sleep=time.sleep) -> None:
        waited = 0
        while True:
            code, status = self.container_status(container_id)
            if code == "FINISHED":
                return
            if code in ("ERROR", "EXPIRED"):
                raise InstagramError(f"인스타그램 영상 처리 실패 ({code}): {status}")
            if waited >= timeout_s:
                raise InstagramError(f"인스타그램 영상 처리가 {timeout_s // 60}분 안에 끝나지 않음 (상태 {code or '?'})")
            sleep(interval_s)
            waited += interval_s

    def publish(self, container_id: str) -> str:
        return str(self._call("POST", f"{self.user_id()}/media_publish", creation_id=container_id)["id"])

    def permalink(self, media_id: str) -> str:
        try:
            return self._call("GET", media_id, fields="permalink").get("permalink", "")
        except InstagramError as e:
            log.warning("게시물 링크 조회 실패: %s", e)
            return ""


def refresh_token(token: str, session: requests.Session | None = None) -> tuple[str, int]:
    """장기 토큰(60일)을 연장한다. (새 토큰, 남은 초). 발급 24시간 이후부터 가능."""
    http = session or requests
    r = http.get(
        f"{GRAPH}/refresh_access_token",
        params={"grant_type": "ig_refresh_token", "access_token": token},
        timeout=60,
    )
    data = r.json() if r.content else {}
    if r.status_code >= 300 or "access_token" not in data:
        err = data.get("error") or {}
        raise InstagramError(err.get("message") or r.text[:300], err.get("code"))
    return data["access_token"], int(data.get("expires_in", 0))
