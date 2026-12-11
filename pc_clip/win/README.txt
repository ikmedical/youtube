네이버 클립 PC 자동 업로드 - 사용 순서

1. install.bat 더블클릭
   - 파이썬과 필요한 프로그램을 설치하고, 매일 11:45 에 run.bat 이 실행되도록 작업 스케줄러에 등록합니다.
   - 프로그램이 12:00 까지 기다렸다가 등록 버튼을 누릅니다.
   - 파이썬을 새로 설치했다면 창을 닫고 install.bat 을 한 번 더 실행하세요.

2. 구글 연결 (시트·드라이브)
   - Google Cloud 콘솔 > API 및 서비스 > 사용자 인증 정보 > 기존 데스크톱 OAuth 클라이언트 > JSON 다운로드
   - 이 폴더에 client_secret.json 이름으로 넣고 google_setup.bat 실행 → 브라우저에서 구글 로그인
   - config.env 를 메모장으로 열어 SHEET_ID, GOOGLE_CHAT_WEBHOOK_URL, NAVER_ACCOUNTS, NAVER_DESCRIPTION 입력

3. 네이버 로그인 (계정마다 한 번)
   - login1.bat → 열린 Edge 창에서 첫 번째 계정 로그인 ('로그인 상태 유지' 켜기)
   - login2.bat → 두 번째 계정
   - 비밀번호는 이 PC 의 브라우저에만 입력되고 어디에도 저장·전송하지 않습니다.

4. 확인
   - rehearsal.bat : 첫 번째 계정으로 입력까지만 하고 등록은 누르지 않음
   - test_upload.bat : 지금 바로 실제 업로드 (두 계정)

- 매일 12시에 PC 가 켜져 있고 Windows 에 로그인돼 있어야 합니다. 꺼져 있었다면 켜진 뒤 바로 실행합니다.
- 결과는 시트 shorts 탭 nc_* 칸과 Google Chat 으로 알려 드립니다. 실행 기록은 logs 폴더.
- 로그인이 풀렸다는 알림이 오면 해당 loginN.bat 을 다시 실행하세요.
