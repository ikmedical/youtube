"""영상을 잠깐 공개 URL 로 올려 두는 곳 (이 저장소의 GitHub Release 첨부파일).

Instagram 로그인 방식 API 는 공개 video_url 만 받으므로, 영상을 이 저장소의
`instagram-temp` 릴리스에 첨부해 URL 을 넘기고, 인스타그램이 가져가면(처리 완료) 바로 지운다.
공개된 시간은 보통 몇 분이며, 파일 이름은 추측하기 어려운 무작위 이름을 쓴다.
"""
from __future__ import annotations

import logging
import os
import secrets

import requests

log = logging.getLogger(__name__)

API = "https://api.github.com"
TAG = "instagram-temp"


class GitHubTempHost:
    def __init__(self, token: str, repo: str, session: requests.Session | None = None):
        if not token or not repo:
            raise SystemExit("[instagram] GITHUB_TOKEN / GITHUB_REPOSITORY 가 필요합니다 (GitHub Actions 에서 실행).")
        self.repo = repo
        self.http = session or requests.Session()
        self.http.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        self._release: dict | None = None

    def _release_info(self) -> dict:
        if self._release is None:
            r = self.http.get(f"{API}/repos/{self.repo}/releases/tags/{TAG}", timeout=30)
            if r.status_code == 404:
                r = self.http.post(
                    f"{API}/repos/{self.repo}/releases",
                    json={
                        "tag_name": TAG,
                        "name": "Instagram 임시 업로드 (자동 관리, 지우지 마세요)",
                        "body": "인스타그램 릴스 게시 중에만 영상이 몇 분간 첨부되고 자동으로 삭제됩니다.",
                        "prerelease": True,
                    },
                    timeout=30,
                )
            r.raise_for_status()
            self._release = r.json()
        return self._release

    def upload(self, path: str, ext: str = ".mp4") -> tuple[str, int]:
        """(공개 URL, asset id)"""
        rel = self._release_info()
        name = f"reel-{secrets.token_hex(12)}{ext.lower() or '.mp4'}"
        upload_url = rel["upload_url"].split("{", 1)[0]
        ctype = "video/quicktime" if ext.lower() == ".mov" else "video/mp4"
        with open(path, "rb") as fh:
            r = self.http.post(
                upload_url,
                params={"name": name},
                data=fh,
                headers={"Content-Type": ctype, "Content-Length": str(os.path.getsize(path))},
                timeout=1800,
            )
        r.raise_for_status()
        asset = r.json()
        log.info("임시 공개 URL 준비: %s", asset["browser_download_url"])
        return asset["browser_download_url"], int(asset["id"])

    def resolve(self, url: str) -> str | None:
        """다운로드 주소가 넘겨주는 실제 파일 주소 (몇 분간 유효)"""
        try:
            r = requests.get(url, allow_redirects=False, stream=True, timeout=30)
            r.close()
            return r.headers.get("Location") if 300 <= r.status_code < 400 else url
        except requests.RequestException as e:
            log.warning("주소 확인 실패: %s", e)
            return None

    def delete(self, asset_id: int) -> None:
        try:
            r = self.http.delete(f"{API}/repos/{self.repo}/releases/assets/{asset_id}", timeout=30)
            if r.status_code not in (204, 404):
                log.warning("임시 파일 삭제 실패 %s: %s", r.status_code, r.text[:200])
        except requests.RequestException as e:
            log.warning("임시 파일 삭제 실패: %s", e)

    def cleanup_all(self) -> int:
        """이전 실행이 중간에 죽어 남은 임시 파일 정리"""
        try:
            rel = self._release_info()
        except requests.RequestException as e:
            log.warning("임시 릴리스 조회 실패: %s", e)
            return 0
        n = 0
        for a in rel.get("assets", []):
            self.delete(int(a["id"]))
            n += 1
        return n
