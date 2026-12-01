"""인스타그램 장기 토큰(60일) 자동 연장. 매주 실행.

Instagram 로그인 방식(IG_API_HOST=graph.instagram.com)일 때만 필요하다.
통합 로그인의 시스템 사용자 토큰(graph.facebook.com, 기본)은 만료되지 않아 아무것도 하지 않는다.

실행: python -m instagram.refresh

- 연장된 토큰이 기존과 다르면 GH_PAT(이 저장소 Secrets 쓰기 권한이 있는 토큰)로
  IG_ACCESS_TOKEN Secret 을 새 값으로 바꾼다.
- GH_PAT 가 없는데 토큰이 바뀌면, 직접 바꿔 넣도록 Chat 으로 알린다. (토큰 값은 알림에 넣지 않음)
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys

from uploader.chat import Chat

from .api import InstagramError, refresh_token

log = logging.getLogger("instagram.refresh")


def save_secret(name: str, value: str, pat: str, repo: str) -> None:
    env = dict(os.environ, GH_TOKEN=pat)
    subprocess.run(
        ["gh", "secret", "set", name, "--repo", repo],
        input=value.encode(), env=env, check=True, capture_output=True,
    )


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    chat = Chat(os.environ.get("GOOGLE_CHAT_WEBHOOK_URL"))
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    host = os.environ.get("IG_API_HOST", "").strip() or "graph.facebook.com"
    if "graph.instagram.com" not in host:
        log.info("시스템 사용자 토큰(%s)은 만료되지 않아 연장할 필요가 없습니다.", host)
        return 0
    if not token:
        log.info("IG_ACCESS_TOKEN 이 아직 없어 건너뜁니다.")
        return 0
    try:
        new, expires_in = refresh_token(token)
    except (InstagramError, ValueError) as e:
        log.error("토큰 연장 실패: %s", e)
        chat.send(
            "⚠️ *인스타그램 토큰 연장 실패*\n"
            f"`{str(e)[:300]}`\n"
            "토큰이 만료되면 릴스 게시가 멈춥니다. docs/SETUP.md 의 '인스타그램' 부분대로 새 토큰을 넣어 주세요.",
            mention=True,
        )
        return 1
    days = expires_in // 86400
    log.info("토큰 연장 완료: 앞으로 약 %d일 유효", days)
    if new == token:
        return 0
    pat = os.environ.get("GH_PAT", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if pat and repo:
        try:
            save_secret("IG_ACCESS_TOKEN", new, pat, repo)
            log.info("IG_ACCESS_TOKEN Secret 을 새 토큰으로 바꿨습니다.")
            return 0
        except subprocess.CalledProcessError as e:
            log.error("Secret 저장 실패: %s", (e.stderr or b"").decode()[:300])
    chat.send(
        "⚠️ *인스타그램 토큰이 새로 발급됐지만 자동 저장하지 못했습니다*\n"
        f"기존 토큰은 약 {days}일 안에 만료됩니다. docs/SETUP.md 의 '인스타그램 → 토큰 자동 연장' 부분대로 "
        "GH_PAT 를 넣거나, 새 토큰을 직접 IG_ACCESS_TOKEN 에 넣어 주세요.",
        mention=True,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
