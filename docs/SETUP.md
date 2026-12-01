# 설정 가이드 (최초 1회)

전체 흐름: **Google Cloud 프로젝트 만들기 → 자격증명 발급 → GitHub Secrets 저장 → 시트 만들기 → 테스트 실행**

계정이 두 개 등장합니다.

| 이름 | 하는 일 | 인증 방법 |
|---|---|---|
| **YouTube 계정** | 영상이 올라갈 채널의 소유 계정 | OAuth refresh token (`YT_REFRESH_TOKEN`) |
| **드라이브 계정** | 공유 드라이브(영상 폴더)와 관리 시트에 접근 | ① 서비스 계정 JSON (`DRIVE_SERVICE_ACCOUNT_JSON`) 또는 ② 그 계정의 OAuth refresh token (`DRIVE_REFRESH_TOKEN`) |

> 두 계정이 같다면 refresh token 하나(`--for both`)로 둘 다 쓸 수 있습니다.

---

## 1. Google Cloud 프로젝트 준비

1. https://console.cloud.google.com 접속 → 상단 프로젝트 선택 → **새 프로젝트** (예: `drive-to-youtube`)
   - 어떤 계정으로 만들어도 됩니다. 보통 YouTube 계정으로 만듭니다.
2. **API 및 서비스 → 라이브러리**에서 아래 3개를 각각 검색해 **사용** 클릭
   - YouTube Data API v3
   - Google Drive API
   - Google Sheets API

## 2. OAuth 동의 화면 + OAuth 클라이언트

1. **API 및 서비스 → OAuth 동의 화면**(또는 *Google 인증 플랫폼*)
   - 사용자 유형: **외부(External)** (Workspace 계정이고 모든 계정이 같은 조직이면 *내부*도 가능)
   - 앱 이름, 지원 이메일만 입력하고 저장
   - **대상(Audience) → 앱 게시(Publish app)** 를 눌러 **프로덕션 단계(In production)** 로 바꿉니다.
     ⚠️ *테스트* 상태로 두면 refresh token 이 **7일 뒤 만료**되어 자동화가 멈춥니다.
     (검증 신청은 필요 없습니다. 로그인할 때 "확인되지 않은 앱" 경고가 뜨면 **고급 → (앱 이름)(으)로 이동** 을 누르면 됩니다.)
2. **사용자 인증 정보 → 사용자 인증 정보 만들기 → OAuth 클라이언트 ID**
   - 애플리케이션 유형: **데스크톱 앱**
   - 만든 뒤 **JSON 다운로드** → `client_secret.json` 으로 저장
   - 여기의 *클라이언트 ID*, *클라이언트 보안 비밀번호* 가 `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` 입니다.

## 3. YouTube refresh token 발급 (내 PC에서 1회)

토큰 발급은 내 PC(Windows)에서 한 번만 하면 됩니다. git 이나 WSL 은 필요 없습니다.

**3-1. 준비 (처음 한 번)**

1. https://www.python.org/downloads/ 에서 Python 설치. 설치 첫 화면에서 **"Add python.exe to PATH"** 체크
2. 이 저장소 코드를 ZIP 으로 받기
   - PR 병합 전: https://github.com/ikmedical/youtube/archive/refs/heads/claude/project-thread-s5q5cc.zip
   - 병합 후: 저장소 첫 화면 **Code → Download ZIP**
3. ZIP 을 원하는 곳(예: `C:\youtube`)에 압축 풀기. 2단계에서 받은 `client_secret.json` 도 같은 폴더에 넣어 두면 편합니다.
4. 압축 푼 폴더(안에 `uploader` 폴더가 보이는 위치)를 탐색기로 열고, 주소창에 `powershell` 입력 후 Enter
5. PowerShell 에서 한 줄씩 실행

```powershell
py -m pip install -r requirements.txt
```

**3-2. YouTube 토큰 발급**

```powershell
py -m uploader.get_refresh_token --client-secret client_secret.json --for youtube
```

브라우저가 열리면 **YouTube 채널 소유 계정**으로 로그인합니다. (브랜드 계정 채널이면 채널 선택 화면에서 해당 채널 선택)
"확인되지 않은 앱" 경고가 나오면 **고급 → (앱 이름)(으)로 이동** → 권한 모두 허용.
PowerShell 에 출력된 `YT_REFRESH_TOKEN` 값을 복사해 둡니다.

> `py` 가 없다고 나오면 `python` 으로 바꿔서 실행하세요.

## 4. 드라이브 계정 인증 (둘 중 하나)

### ① 서비스 계정 (권장, 공유 드라이브에 외부 멤버 추가가 허용될 때)

1. Cloud 콘솔 **IAM 및 관리자 → 서비스 계정 → 서비스 계정 만들기** (이름 예: `drive-uploader`, 역할은 지정하지 않아도 됨)
2. 만든 서비스 계정 → **키 → 키 추가 → 새 키 만들기 → JSON** → 파일 다운로드
3. 서비스 계정 이메일(`...@...iam.gserviceaccount.com`)을 복사
4. **드라이브 계정**으로 Google Drive 접속 → 해당 공유 드라이브 → **멤버 관리** → 위 이메일을 **콘텐츠 관리자**로 추가
   - "조직 외부 사용자를 추가할 수 없음" 이 나오면 Workspace 관리자 설정 때문이니 ②를 쓰세요.
5. 다운로드한 JSON 파일의 **내용 전체**를 `DRIVE_SERVICE_ACCOUNT_JSON` 시크릿에 붙여 넣습니다.

### ② 드라이브 계정의 OAuth refresh token

3-1 과 같은 PowerShell 창에서:

```powershell
py -m uploader.get_refresh_token --client-secret client_secret.json --for drive
```

브라우저에서 **공유 드라이브에 접근할 수 있는 계정(회사 계정)**으로 로그인 → 출력된 `DRIVE_REFRESH_TOKEN` 저장.
(같은 OAuth 클라이언트를 씁니다. 동의 화면이 *외부* + *프로덕션* 이어야 다른 계정도 로그인됩니다.)

## 5. 폴더 ID 확인

공유 드라이브에서 영상이 올라오는 폴더를 열면 주소가
`https://drive.google.com/drive/folders/1AbCdEf...` 입니다. `folders/` 뒤가 **`DRIVE_FOLDER_ID`** 입니다.
업로드 후 파일을 옮기고 싶다면 완료 폴더를 하나 만들어 같은 방법으로 **`DONE_FOLDER_ID`** 를 확인합니다.

## 6. Google Chat 웹훅

1. Google Chat에서 알림을 받을 **스페이스** 열기 → 스페이스 이름 클릭 → **앱 및 통합(Apps & integrations)** → **웹훅 추가**
2. 이름 입력(예: `YouTube 업로더`) → 저장 → 생성된 URL 복사 → `GOOGLE_CHAT_WEBHOOK_URL`
   - 웹훅은 Google Workspace 계정에서만 사용할 수 있습니다.

### 6-0. 성공 / 실패 알림을 다른 스페이스로 — 선택

실패·조치 필요 알림만 다른 스페이스에서 받으려면, 그 스페이스에서도 웹훅을 만들어 Secret **`GOOGLE_CHAT_ERROR_WEBHOOK_URL`** 에 넣으세요.
- 성공·안내 알림 → `GOOGLE_CHAT_WEBHOOK_URL`
- 실패, 업로드 보류(설명 파일 없음), 썸네일·재생목록 실패 등 **사람 확인이 필요한 알림**(태그가 붙는 알림) → `GOOGLE_CHAT_ERROR_WEBHOOK_URL`
- 비워 두면 모두 `GOOGLE_CHAT_WEBHOOK_URL` 로 갑니다. "Google Chat 알림 테스트" 작업을 돌리면 두 곳에 각각 테스트 메시지가 갑니다.

### 6-1. 사람 태그(멘션) — 선택

실패하거나 사람이 조치해야 할 때(업로드 실패, 설명 파일 없음, 설정 오류, 재생목록 추가 실패 등)만 지정한 사람을 태그합니다. 업로드 성공 알림은 태그하지 않습니다.

1. 태그할 사람은 해당 Chat 스페이스의 **멤버**여야 합니다.
2. GitHub Variables 에 `CHAT_MENTIONS` 를 만들고 쉼표로 구분해 입력
   - 먼저 이메일로 시도: `hjs@ikmedicare.com, cgh@ikmedicare.com, ksy@ikmedicare.com`
3. **Actions → "Google Chat 알림 테스트" → Run workflow** 로 테스트 메시지 전송
4. 이름이 **파란색 태그**로 보이고 알림이 가면 끝. 이메일이 그냥 글자로 보이면 웹훅이 이메일 태그를 지원하지 않는 것이니, 숫자 사용자 ID로 바꿔 주세요.

**숫자 사용자 ID 찾는 법 (PC 크롬)**
1. https://chat.google.com 에서 해당 스페이스 열기
2. 그 사람이 쓴 메시지의 **이름** 위에서 마우스 오른쪽 클릭 → **검사**
3. 개발자 도구에 강조된 줄 근처에서 `user/human/` 뒤의 긴 숫자(약 21자리)를 찾기
   (예: `data-member-id="user/human/112233445566778899001"` → `112233445566778899001`)
4. `CHAT_MENTIONS` 에 숫자들을 쉼표로 구분해 저장 (예: `1122...001, 2233...002`)

이메일과 숫자 ID 를 섞어 써도 됩니다. `all` 을 넣으면 스페이스 전체를 태그합니다.

## 7. GitHub에 저장

저장소 **Settings → Secrets and variables → Actions**

**Secrets** (New repository secret)

| 이름 | 값 |
|---|---|
| `GOOGLE_CLIENT_ID` | 2단계 클라이언트 ID |
| `GOOGLE_CLIENT_SECRET` | 2단계 클라이언트 보안 비밀번호 |
| `YT_REFRESH_TOKEN` | 3단계 |
| `DRIVE_SERVICE_ACCOUNT_JSON` *또는* `DRIVE_REFRESH_TOKEN` | 4단계 |
| `DRIVE_FOLDER_ID` | 5단계 |
| `GOOGLE_CHAT_WEBHOOK_URL` | 6단계 |
| `SHEET_ID` | 8단계에서 만든 뒤 저장 |
| `DONE_FOLDER_ID` | (선택) 완료 폴더 |

**Variables** (선택, 비우면 기본값)

| 이름 | 기본값 | 설명 |
|---|---|---|
| `YT_PRIVACY_STATUS` | `private` | `private` / `unlisted` / `public` (공개 예약을 쓰면 무시되고 비공개로 올라감) |
| `YT_PUBLISH_SCHEDULE` | `MON 08:00` | 공개 예약 요일·시각 (`TIMEZONE` 기준). 한 주에 한 개씩, 비어 있는 다음 주로 예약. 끄려면 `none` |
| `VIDEO_ORDER` | `created` | 업로드·예약 순서. `created`(드라이브에 올라온 순) / `name`(파일 이름순, 숫자 인식) |
| `YT_TITLE_TEMPLATE` | `{stem}` | 사용 가능: `{stem}`(확장자 뺀 파일명) `{name}` `{date}` `{datetime}` `{created_date}` |
| `YT_DESCRIPTION_TEMPLATE` | `{description}` | 설명 형식. `{description}` = 같은 이름 설명 파일 내용. 그 외 제목과 같은 치환자 사용, 줄바꿈은 `\n` |
| `REQUIRE_DESCRIPTION_FILE` | `true` | 같은 이름의 설명 파일이 없으면 업로드를 보류하고 Chat 으로 알린 뒤 다음날 다시 확인. `false` 면 설명 없이 바로 업로드 |
| `YT_TAGS` | (빈 값) | 쉼표로 구분 |
| `YT_PLAYLIST_ID` | (빈 값) | 업로드한 영상을 넣을 기본 재생목록 ID 또는 URL |
| `PLAYLIST_FROM_FOLDER` | `true` | 하위 폴더 이름과 **같은 제목의 재생목록**이 채널에 있으면 자동으로 그 재생목록에 추가 |
| `YT_PLAYLIST_MAP` | (빈 값) | 하위 폴더별 재생목록. `폴더이름=재생목록ID` 를 `;` 또는 줄바꿈으로 구분 (예: `강의=PLaaa;쇼츠=PLbbb`). `INCLUDE_SUBFOLDERS=true` 필요 |
| `YT_CATEGORY_ID` | `22` | 22=People & Blogs, 27=Education, 28=Science & Technology |
| `YT_MADE_FOR_KIDS` | `false` | 아동용 여부 |
| `MAX_UPLOADS_PER_RUN` | `3` | 한 번 실행에 올릴 최대 개수 |
| `MAX_ATTEMPTS` | `3` | 실패 시 최대 재시도 횟수 |
| `MIN_FILE_AGE_MINUTES` | `10` | 최근 N분 내 수정된 파일은 아직 올라오는 중으로 보고 다음 실행으로 미룸 |
| `AFTER_UPLOAD` | `DONE_FOLDER_ID` 가 있으면 `move`, 없으면 `keep` | `move` 면 업로드 후 영상·설명 파일·썸네일을 `DONE_FOLDER_ID` 안의 **영상 이름 폴더**로 함께 옮김 |
| `INCLUDE_SUBFOLDERS` | `false` | 하위 폴더까지 찾을지 |
| `CHAT_MENTIONS` | (빈 값) | 실패·조치 필요 알림에서 태그할 사람 (6-1 참고) |
| `TIMEZONE` | `Asia/Seoul` | 시트·제목의 시간대 |
| `SHEET_TAB` | `uploads` | 시트 탭 이름 |

### 설명(Description) 파일

영상과 **같은 폴더에 같은 이름**으로 설명 파일을 두면 그 내용이 YouTube 설명이 됩니다.

```
공유 드라이브 폴더/
  ├─ 1강 소개.mp4
  └─ 1강 소개.docx   ← 이 파일의 글이 설명으로 들어감
```

- 지원 형식: **Word(.docx)**, **Google 문서**, **.txt** (같은 이름이 여러 개면 docx → Google 문서 → txt 순)
- 이름 비교는 확장자·대소문자·앞뒤 공백을 무시합니다.
- 글자만 가져옵니다(굵게, 링크 서식, 이미지는 빠짐). URL 을 글로 적어 두면 YouTube 에서 자동으로 링크가 됩니다.
- YouTube 제한: 최대 5,000 바이트(한글 약 1,600자). 넘으면 잘리고, `<` `>` 는 지워집니다.
- **설명 파일이 없으면** (기본):
  1. 업로드하지 않고 Chat 으로 "설명 파일이 없어 보류" 알림 (어떤 이름의 워드 파일이 필요한지 함께 표시)
  2. 시트에 `waiting` 상태와 다시 확인할 날짜(`next_try_date`, 다음날)를 기록
  3. 다음날 첫 실행에서 다시 확인 → 파일이 있으면 업로드, 여전히 없으면 다시 알리고 하루 더 대기 (하루 한 번만 알림)
  - 급하게 바로 올리고 싶으면 시트에서 `next_try_date` 를 지우면 다음 실행에서 바로 다시 확인합니다.
  - 설명 없이 바로 올리려면 `REQUIRE_DESCRIPTION_FILE=false`
- 공통 문구를 붙이려면 예: `YT_DESCRIPTION_TEMPLATE` = `{description}\n\n구독과 좋아요 부탁드립니다!`
- 업로드가 끝나면 영상·설명 파일·썸네일을 완료 폴더 안에 **영상 이름으로 만든 폴더**로 함께 옮깁니다. (`DONE_FOLDER_ID` 설정 시 기본 동작) 이미 올렸는데 원래 폴더에 남아 있는 영상도 다음 실행 때 같은 방식으로 정리됩니다.
- 시트 `description_file` 칸에 어떤 파일을 썼는지 기록됩니다.

### 공개 예약 (매주 월요일 오전 8시, 한 주에 한 개)

- 영상은 **비공개**로 올라가고, **다가오는 월요일 08:00(한국시간)** 에 공개되도록 예약됩니다.
- **한 주에 한 개씩** 순서대로 예약합니다. 그 월요일에 이미 예약된 영상이 있으면 그다음 주, 또 있으면 그다음 주… 로 밀립니다.
- "이미 예약됨" 판단 기준
  1. 관리 시트에 기록된 예약(`publish_at`)
  2. YouTube 채널에 이미 공개 예약이 걸린 영상 (Studio 에서 직접 예약한 것 포함, 최근 업로드 300개 확인)
  - **월요일 08:00 에 정확히 예약된 영상**이 있을 때만 그 주가 찬 것으로 봅니다. 같은 월요일이라도 다른 시각 예약이나 다른 요일 예약은 상관없습니다.
- 순서: 기본은 드라이브에 **올라온 순서**. 파일 이름순(`1강, 2강, …, 10강`)으로 하려면 `VIDEO_ORDER=name`
  - 설명 파일이 없어 보류된 영상은 순서를 건너뛰고, 파일이 생긴 뒤 비어 있는 다음 주로 예약됩니다.
- 월요일 07:00 이후(공개 1시간 전 이내)에는 그 주 월요일은 건너뜁니다.
- 예약 시각은 시트 `publish_at` 칸과 Chat 알림에 표시됩니다. Studio 에서 바꾸면 다음 실행부터 그 날짜를 기준으로 계산합니다(시트 값은 그대로 남으니 필요하면 같이 고쳐 주세요).
- ⚠️ **API 감사를 받지 않은 Cloud 프로젝트**로 올린 영상은 YouTube 가 비공개로 잠가 두기 때문에 **예약 공개도 실행되지 않습니다.** 감사 통과 전까지는 Studio 에서 직접 공개 예약을 걸어야 합니다. (아래 "알아둘 제약" 참고)

### 썸네일 파일

영상과 같은 폴더에 **같은 이름의 이미지(.jpg / .png)** 를 두면 썸네일로 적용됩니다.

```
하위 폴더/
  ├─ 1강 소개.mp4
  ├─ 1강 소개.docx   ← 설명
  └─ 1강 소개.jpg    ← 썸네일
```

- 권장 크기 1280×720 (16:9). YouTube 제한은 2MB 이며, 넘으면 자동으로 줄여서 올립니다.
- 썸네일 파일이 없으면 YouTube 자동 썸네일을 사용하고, 업로드는 그대로 진행합니다.
- ⚠️ 맞춤 썸네일은 **채널 인증(전화번호)** 이 되어 있어야 합니다: https://www.youtube.com/verify
- 적용에 실패하면 업로드는 성공으로 두고, Chat 에 태그와 함께 경고를 보냅니다.

### 재생목록 지정

재생목록은 아래 순서로 정합니다.
1. `YT_PLAYLIST_MAP` 에 적힌 폴더 → 재생목록
2. **하위 폴더 이름과 제목이 같은 재생목록** (채널에 미리 만들어 두기, 공백·대소문자 차이는 무시)
3. `YT_PLAYLIST_ID` (기본 재생목록)
4. 셋 다 없으면 재생목록에 넣지 않음

- 재생목록 ID: YouTube 에서 재생목록을 열면 주소가 `...playlist?list=PLxxxx` 입니다. `list=` 뒤가 ID 이고, URL 전체를 넣어도 됩니다.
- 모든 영상을 한 재생목록에 넣으려면 `YT_PLAYLIST_ID` 만 설정
- 드라이브 하위 폴더마다 다른 재생목록에 넣으려면 `INCLUDE_SUBFOLDERS=true` + `YT_PLAYLIST_MAP` 설정. 매핑에 없는 폴더(와 최상위 폴더)의 영상은 `YT_PLAYLIST_ID` 로 갑니다.
- 재생목록은 YouTube 채널 계정이 소유한 것이어야 합니다. 추가 1건당 할당량 50 units 가 더 듭니다.
- 재생목록 추가가 실패해도 업로드는 성공으로 기록되고, 시트 `error` 칸과 Chat 에 경고가 남습니다.

## 8. 관리 시트 만들기

**Actions → "업로드 관리 시트 만들기 (최초 1회)" → Run workflow**

- 드라이브 계정 권한으로 공유 드라이브 안에 `YouTube 업로드 관리` 시트를 만듭니다. (기본 위치: `DRIVE_FOLDER_ID` 폴더, 다른 폴더를 원하면 입력)
- 실행 결과 요약과 Chat 에 `SHEET_ID` 가 나옵니다 → 7단계의 `SHEET_ID` 시크릿에 저장하세요.
- 이미 있는 시트를 쓰고 싶다면 그 시트를 드라이브 계정(또는 서비스 계정)에 **편집자**로 공유하고 ID만 `SHEET_ID` 에 넣으면 됩니다. 탭과 헤더는 자동으로 만들어집니다.

## 9. 테스트

1. **Actions → "Drive → YouTube 업로드" → Run workflow → dry_run 체크** → 올릴 대상 목록만 로그로 확인
2. dry_run 해제 후 `max_uploads` 에 `1` 을 넣어 1개만 실제 업로드
3. 이상 없으면 매시간 자동 실행됩니다. 주기를 바꾸려면 `.github/workflows/drive-to-youtube.yml` 의 `cron` 수정 (UTC 기준, 한국시간 -9시간)

---

## 알아둘 제약

- **YouTube API 미심사 프로젝트는 업로드 영상이 '비공개'로 고정됩니다.** 2020-07-28 이후 만든 Cloud 프로젝트는 [YouTube API 감사(Audit)](https://support.google.com/youtube/contact/yt_api_form)를 통과해야 공개/일부공개 업로드가 됩니다. 그 전까지는 비공개로 올라가며, YouTube Studio에서 수동으로 공개 전환할 수 있습니다.
- **일일 할당량**: 기본 10,000 units/일, 업로드 1건이 약 1,600 units → **하루 약 6개**. 한도에 걸리면 해당 파일은 시트에 `queued` 로 남고 다음 실행에서 이어서 올립니다. 할당량은 미국 태평양 시간 자정(한국 오후 4~5시)에 초기화됩니다.
- **GitHub 스케줄 지연**: 예약 실행은 5~30분 늦을 수 있습니다.
- **스케줄 자동 비활성화**: 공개 저장소는 60일간 활동이 없으면 스케줄이 꺼집니다. 워크플로 마지막 단계(Keepalive)가 이를 방지합니다.
- **용량**: GitHub 러너 디스크 여유 공간은 약 14GB입니다. 그보다 큰 영상은 실패합니다.

## 시트 사용법

| status | 의미 | 사람이 할 일 |
|---|---|---|
| `success` | 업로드 완료 | - |
| `failed` | 실패, `MAX_ATTEMPTS` 까지 자동 재시도 | 계속 실패하면 `error` 확인 |
| `queued` | 할당량 초과로 대기 | - (다음 실행에서 자동 진행) |
| `uploading` | 업로드 도중 실행이 중단됨 | YouTube Studio에서 올라갔는지 확인 후 `success` 또는 `queued` 로 변경 |
| `waiting` | 설명 파일이 없어 보류 중, `next_try_date` 에 다시 확인 | 같은 이름의 워드 파일 올리기 |
| `skip` | 업로드 제외 | 올리지 않을 파일은 행을 추가하고 `drive_file_id` + `skip` 입력 |

다시 올리고 싶은 파일은 status 를 `queued` 로 바꾸면 됩니다.

---

## 숏츠 자동 업로드 (별도 작업)

숏츠는 **"Drive → YouTube 숏츠 업로드"** 작업(`.github/workflows/shorts-to-youtube.yml`)이 따로 처리합니다. 일반 영상 작업과 같은 방식(업로드 → 시트 기록 → 썸네일·재생목록 → 완료 폴더 이동 → Chat 알림)이며, 다른 점은 아래와 같습니다.

| 항목 | 일반 영상 | 숏츠 |
|---|---|---|
| 실행 시각 | 매시 7분 | 매시 37분 |
| 영상 폴더 | `DRIVE_FOLDER_ID` | `SHORTS_DRIVE_FOLDER_ID` |
| 완료 폴더 | `DONE_FOLDER_ID` 안에 영상 이름 폴더를 만들어 이동 | `SHORTS_DONE_FOLDER_ID` 에 바로 이동 (폴더 안 만듦) |
| 시트 | 같은 시트의 `uploads` 탭 | 같은 시트의 `shorts` 탭 (자동 생성) |
| 설명 | 같은 이름 워드 파일 (없으면 보류) | `SHORTS_DESCRIPTION` 고정 설명 (모든 숏츠 동일) |
| 공개 예약 | 매주 월 08:00, 한 주에 한 개 | **매일** 08:00, 하루에 한 개 (`SHORTS_PUBLISH_SCHEDULE`) |
| 재생목록 | 폴더 이름 / 설정에 따라 추가 | 넣지 않음 |
| Chat 머리말 | `[영상]` | `[숏츠]` |

### 설정

**Secrets 또는 Variables**
- `SHORTS_DRIVE_FOLDER_ID` : 숏츠 영상이 올라오는 공유 드라이브 폴더 ID
- `SHORTS_DONE_FOLDER_ID` : (선택) 업로드 후 옮길 숏츠 완료 폴더 ID

**Variables**
| 이름 | 기본값 | 설명 |
|---|---|---|
| `SHORTS_DESCRIPTION` | (빈 값) | 모든 숏츠에 들어갈 설명. 여러 줄 입력 가능 |
| `SHORTS_PUBLISH_SCHEDULE` | `DAILY 08:00` | 매일 공개 시각. 하루에 한 개씩, 비어 있는 다음 날로 예약 |
| `SHORTS_TITLE_TEMPLATE` | `{stem}` | 제목 형식 (예: `{stem} #shorts`) |
| `SHORTS_TAGS` | (빈 값) | 태그, 쉼표로 구분 |
| `SHORTS_INCLUDE_SUBFOLDERS` | `INCLUDE_SUBFOLDERS` 값 | 하위 폴더까지 찾을지 |
| `SHORTS_MAX_UPLOADS_PER_RUN` | `3` | 한 번 실행에 올릴 최대 개수 |

- 숏츠는 일반 영상과 다른 폴더를 씁니다. (혹시 일반 영상 폴더 안에 두더라도 일반 영상 작업은 숏츠 폴더를 자동으로 건너뜁니다)
- 같은 이름의 이미지가 있으면 썸네일로 적용을 시도합니다. (YouTube 정책상 숏츠 썸네일은 앱에서만 바꿀 수 있는 경우가 있어 실패하면 경고만 남깁니다)
- **예약 판단**: 채널의 기존 예약 중 3분 이하 영상만 숏츠 예약으로 봅니다. 그래서 월요일 08:00 일반 영상과 같은 시각의 숏츠가 서로 자리를 막지 않습니다.
- YouTube 가 숏츠로 인식하려면 **세로(또는 정사각형) 영상, 3분 이하** 여야 합니다.
- ⚠️ 하루 업로드 한도(약 6개)는 일반 영상과 숏츠가 **함께** 씁니다.

---

## 인스타그램 릴스 자동 게시 (별도 작업)

**"숏츠 → 인스타그램 릴스 게시"** 작업(`.github/workflows/shorts-to-instagram.yml`, 코드 `instagram/`)이 유튜브에 올라간 숏츠를 **같은 영상으로, 하루에 1개씩 매일 오전 8시에** 인스타그램 릴스로 게시합니다.

```
[30분마다 GitHub Actions]
   └─ 오전 8시가 다가오면(40분 전부터) 시트 shorts 탭에서 오늘 유튜브에 공개되는 숏츠 1개 선택
   └─ 드라이브에서 영상 다운로드 → 인스타그램에 넘겨 처리
   └─ 오전 8시 정각에 게시 (캡션: 유튜브 제목 + IG_DESCRIPTION) → 시트 ig_* 칸에 기록 → Chat 알림
```

- **하루 1개, 오전 8시만**: 그날 이미 올린 게 있으면 재시도·수동 실행이라도 더 올리지 않습니다. 그날 유튜브에 공개되는 숏츠를 먼저 올리고, 없으면 실패 등으로 밀린 것 중 가장 오래된 것을 올립니다. 유튜브 공개 전인 숏츠는 올리지 않습니다.
- 인스타그램 API 에는 예약 게시 기능이 없어서, 이 작업이 8시까지 기다렸다가 직접 게시합니다. GitHub 예약 실행은 늦게 시작할 때가 있어 30분마다 확인하고 미리 준비해 둡니다. 실행이 늦으면 몇십 분 늦게 게시될 수 있고, 11시(8시 + 3시간)까지 못 올리면 그날은 건너뛰고 다음 날 8시에 올립니다.
- 인스타 연동 **전에 이미 공개된 숏츠**(처음 실행한 날보다 전에 공개된 것)는 올리지 않고 시트에 `ig_status=skip` 으로 표시합니다. 그래도 올리려면 그 행의 `ig_status` 를 `failed`, `ig_attempts` 를 `0` 으로 바꾸면 다음 실행에서 올립니다.
- 영상은 Meta 서버로 **직접 업로드**합니다. 혹시 직접 업로드가 안 되면 이 저장소의 `instagram-temp` 릴리스(Releases)에 무작위 이름으로 잠깐 올려 공개 URL 로 넘기고, 인스타그램이 가져가면(보통 1~3분) **바로 삭제**합니다. 이 릴리스가 생기면 지우지 마세요.

### 1) 인스타그램 토큰 발급 (Meta 앱, 통합 로그인)

새로 만든 Meta 앱은 **"API setup with Unified login"(통합 로그인)** 만 쓸 수 있습니다. 이 방식의 토큰은 비즈니스 포트폴리오의 **시스템 사용자 액세스 토큰**이라 **만료되지 않습니다.** (페이스북 페이지는 필요 없습니다)

준비물: 인스타그램 **프로페셔널(비즈니스/크리에이터) 계정**, **비즈니스 포트폴리오**, Meta 개발자 앱 (Instagram 사용 사례)

**① 앱 구성 만들기**
1. [Meta for Developers](https://developers.facebook.com/apps/) → 내 앱 → **Instagram API** 사용 사례 → **API setup with Unified login**
2. **"새로운 구성 만들기"** → 권한은 `instagram_basic`, `instagram_content_publish` 만 있으면 됩니다. (`ads_*`, 메시지·댓글 권한은 필요 없음) → 비즈니스 자산으로 **Instagram 계정** 선택 → 저장

**② 시스템 사용자 토큰 만들기**
1. [비즈니스 설정](https://business.facebook.com/settings) → **계정 → Instagram 계정** 에 올릴 인스타 계정이 있는지 확인 (없으면 추가). **계정 → 앱** 에 위 앱도 연결되어 있어야 합니다.
2. **사용자 → 시스템 사용자** → 추가 (이름 예: `youtube-uploader`, 역할: 관리자)
3. 그 시스템 사용자 → **자산 할당** → Instagram 계정(콘텐츠 관리 권한 켜기)과 앱(앱 관리 권한) 할당
4. **새 토큰 생성** → 앱 선택 → 만료: **안 함(Never)** → 권한 `instagram_basic`, `instagram_content_publish` 체크 → 생성 → 토큰 복사
   - (①의 구성 화면에서 토큰을 바로 만들 수 있으면 그걸 써도 됩니다. 어느 쪽이든 "시스템 사용자 액세스 토큰"이면 됩니다.)

**③ GitHub 에 저장**
GitHub 저장소 → Settings → Secrets and variables → Actions → **New repository secret**
- `IG_ACCESS_TOKEN` : 방금 복사한 토큰
- `IG_USER_ID` : 인스타그램 계정 ID (선택, 아래 참고)
- ⚠️ 토큰은 채팅·메일·시트에 붙여 넣지 말고 여기에만 넣으세요.

**인스타그램 계정 ID(`IG_USER_ID`) 찾기**
- 비워 두면 작업이 토큰으로 자동으로 찾습니다. 3) 테스트(dry run)를 돌리면 로그에 `인스타그램 계정: @아이디 (IG_USER_ID = 1784...)` 처럼 나옵니다.
- 자동으로 못 찾거나 계정이 여러 개면, 그 숫자를 `IG_USER_ID` 에 넣으세요. 비즈니스 설정 → 계정 → Instagram 계정 → 계정을 누르면 나오는 **ID** 도 확인용으로 볼 수 있습니다. (보통 `1784` 로 시작하는 17자리 숫자)

드라이브·시트는 유튜브 작업에 넣은 Secret 을 그대로 씁니다. 추가로 넣을 것은 `IG_ACCESS_TOKEN` (+ 선택 `IG_USER_ID`, `IG_CHAT_WEBHOOK_URL`, `IG_CHAT_ERROR_WEBHOOK_URL`) 입니다.

### 1-1) 인스타 전용 Chat 알림 (선택)

인스타 알림을 다른 Google Chat 스페이스로 받으려면, 그 스페이스에서 웹훅을 만들고(위 6. Google Chat 웹훅과 같은 방법) Secret **`IG_CHAT_WEBHOOK_URL`** 에 넣으세요. 비워 두면 유튜브와 같은 `GOOGLE_CHAT_WEBHOOK_URL` 로 보냅니다.
태그할 사람도 다르게 하려면 Variable **`IG_CHAT_MENTIONS`** 에 넣으세요(형식은 `CHAT_MENTIONS` 와 같음). 비우면 `CHAT_MENTIONS` 를 씁니다.

성공과 실패를 나누려면:
- 성공 알림(게시 완료: 제목·링크, 안내) → **`IG_CHAT_WEBHOOK_URL`**
- 실패·조치 필요 알림(게시 실패, 토큰 만료·연장 실패 등, 태그가 붙는 알림) → Secret **`IG_CHAT_ERROR_WEBHOOK_URL`**
- `IG_CHAT_ERROR_WEBHOOK_URL` 을 비우면 실패 알림도 `IG_CHAT_WEBHOOK_URL` 로 갑니다.

알림 모양: 모든 인스타 알림 앞에 `[서초포낙]` 이 붙습니다(Variable `IG_CHAT_LABEL` 로 변경). 게시 성공 알림은 **제목과 릴스 링크만** 보냅니다.

### 2) 토큰 연장 — 통합 로그인이면 필요 없음

시스템 사용자 토큰은 만료되지 않아 따로 할 일이 없습니다. 토큰이 취소되거나 권한이 빠지면 게시 실패 알림(태그 포함)으로 알려 드리니, 그때 ②대로 새 토큰을 만들어 `IG_ACCESS_TOKEN` 을 바꿔 넣으면 됩니다.

<details><summary>예전 방식(Instagram 로그인, 60일 토큰)을 쓰는 경우</summary>

Variable `IG_API_HOST` 를 `graph.instagram.com` 으로 설정하면 Instagram 로그인 방식으로 동작합니다. 이 토큰은 60일 뒤 만료되므로 **"인스타그램 토큰 자동 연장"** 작업(`instagram-token-refresh.yml`)이 매주 월요일 낮 12시(한국)에 연장합니다. 연장 때 토큰 값이 바뀌면 Secret 을 새 값으로 저장하기 위해 `GH_PAT` Secret 이 필요합니다. (GitHub → Settings → Developer settings → Fine-grained tokens → 이 저장소만, 권한 **Secrets: Read and write**)
통합 로그인(기본)에서는 이 작업이 실행돼도 아무것도 하지 않습니다.
</details>

### 3) 테스트

**실제로 하나 올려 보기**: Actions → "숏츠 → 인스타그램 릴스 게시" → Run workflow → `test_post` 에 숏츠 **파일 이름**(시트 shorts 탭의 file_name, 확장자는 빼도 됨)을 넣고 실행하면 그 숏츠를 **지금 바로** 게시합니다. (시각·하루 1개 규칙과 시작일을 무시. 이미 인스타에 올라간 숏츠는 거부)

**자동 게시 시작일**: Variable `IG_START_DATE` (기본 `2026-12-04`). 이 날 08:00 부터 자동 게시하고, 그 전에 유튜브에 공개된 숏츠는 자동으로 올리지 않습니다(ig_status=skip).

Actions → **"숏츠 → 인스타그램 릴스 게시"** → Run workflow → `dry_run` 체크 → 로그에서 게시 예정 숏츠와 **캡션**을 확인합니다. (dry run 에서는 시트에 아무것도 기록하지 않습니다)

### 캡션 / 옵션 (Variables, 모두 선택)

| 이름 | 기본값 | 설명 |
|---|---|---|
| `IG_DESCRIPTION` | (빈 값) | 제목 아래 빈 줄 다음에 붙일 문구·해시태그. 비우면 캡션은 **유튜브 제목만** |
| `IG_CAPTION_TEMPLATE` | `{title}` + 빈 줄 + `{description}` | 캡션 형식을 바꾸고 싶을 때만. `{title}` 유튜브 제목, `{description}` 위 `IG_DESCRIPTION`, `{stem}` 파일 이름, `{youtube_url}` 유튜브 링크 |
| `IG_SHARE_TO_FEED` | `true` | 릴스를 프로필 피드에도 표시 |
| `IG_THUMB_OFFSET_MS` | (빈 값) | 커버로 쓸 장면 위치(밀리초). 예: `1500` |
| `IG_MAX_WAIT_MINUTES` | `40` | 게시 시각 몇 분 전부터 미리 준비하고 기다릴지 |
| `IG_PUBLISH_TIME` | `08:00` | 매일 게시 시각 (하루 1개) |
| `IG_PUBLISH_WINDOW_HOURS` | `3` | 게시 시각이 지나도 이 시간 안이면 게시, 넘으면 다음 날로 |
| `IG_MAX_ATTEMPTS` | `3` | 실패 시 최대 시도 횟수 |
| `IG_USER_ID` | (자동) | 인스타그램 계정 ID. Secret 으로 넣어도 됨 |
| `IG_UPLOAD_MODE` | `auto` | `auto`: 직접 업로드, 안 되면 임시 공개 URL / `resumable`: 직접 업로드만 / `url`: 임시 공개 URL 만 |
| `IG_API_HOST` | `graph.facebook.com` | 예전 Instagram 로그인 토큰을 쓸 때만 `graph.instagram.com` |

- 캡션은 최대 2,200자, 해시태그 30개까지입니다. (인스타그램 제한)
- 릴스 영상 조건: MP4/MOV, 3초~15분, 300MB 이하, 세로 9:16 권장.
- 인스타그램 API 게시 한도는 계정당 24시간에 50~100개라 하루 1개는 문제없습니다.

### 시트 ig_* 칸

`shorts` 탭 오른쪽에 자동으로 칸이 추가됩니다.

| 칸 | 내용 |
|---|---|
| `ig_status` | 비어 있음(대기) / `uploading` / `success` / `failed` / `skip` |
| `ig_attempts` | 시도 횟수 |
| `ig_started_at`, `ig_published_at` | 시작·게시 시각 |
| `ig_media_id`, `ig_url` | 인스타그램 게시물 ID·링크 |
| `ig_error` | 실패 이유 |

- 어떤 숏츠를 인스타에 올리지 않으려면 `ig_status` 에 `skip` 을 적으세요.
- 실패한 것을 다시 올리려면 `ig_attempts` 를 `0` 으로 바꾸세요. (`ig_status=failed` 는 그대로 두면 됩니다)
