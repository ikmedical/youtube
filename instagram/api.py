"""Instagram API with Instagram Login (graph.instagram.com) 로 릴스를 게시한다.

흐름: 컨테이너 생성(video_url) → 처리 완료(FINISHED) 대기 → media_publish
- Instagram 로그인 방식에서는 영상 파일을 직접 올리는 방법이 없고, 공개 URL(video_url)만 받는다.
  그래서 temp_host.py 가 영상을 잠깐 공개 URL 로 올려 두고, 처리가 끝나면 바로 지운다.
- API 자체에는 예약 게시 기능이 없어, 예약 시각에 이 작업이 직접 media_publish 를 호출한다.
"""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger(__name__)

GRAPH = "https://graph.instagram.com"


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
    def __init__(self, access_token: str, api_version: str = "v23.0", session: requests.Session | None = None):
        self.token = access_token
        self.base = f"{GRAPH}/{api_version}"
        self.http = session or requests.Session()
        self._user_id: str | None = None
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
        if self._user_id is None:
            me = self._call("GET", "me", fields="user_id,username")
            self._user_id = str(me.get("user_id") or me["id"])
            self.username = me.get("username")
        return self._user_id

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
