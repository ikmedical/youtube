"""Google API(시트·드라이브) 일시 오류 재시도 횟수.

googleapiclient 의 `request.execute(num_retries=N)` 는 429·5xx(500/502/503/504 등),
속도 제한 403, 연결 끊김을 지수 백오프(대기 rand()×2^n 초)로 다시 시도한다.
6번이면 최대 약 2분까지 기다리므로 구글 쪽 잠깐의 503 정도는 넘어간다.
"""
GOOGLE_API_RETRIES = 6
