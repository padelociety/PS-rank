# 한 PC 로 코트 두 면 방송 — 2호점(빠델소사이어티 아카데미 · PSA)

2026-12-11 · 사용자 *"2호점에서도 리그 할꺼야 … 태블릿마다 각 해당된 리그나 대회나 매치만 보여주는거"*.

코트마다 **방송 하나 = OBS 하나 = 방송 서버(stream_server) 하나** 다. 한 PC 에서 두 면을 하려면 둘을 **폴더째 두 벌**로 둔다.

| | 코트 1 | 코트 2 |
|---|---|---|
| OBS(포터블) 폴더 | `C:\OBS-court1` | `C:\OBS-court2` |
| OBS WebSocket 포트 | 4455 | 4456 |
| 방송 서버 폴더 | `C:\dev\PS-rank-court1` | `C:\dev\PS-rank-court2` |
| 방송 서버 포트(`config.json` `server.port`) | 5000 | 5001 |
| 태블릿이 여는 주소 | `https://psa1.padelsociety.co.kr` (예비 `http://<PC IP>:5000`) | `https://psa2.padelsociety.co.kr` (예비 `http://<PC IP>:5001`) |
| OBS 띄우는 작업(`obs.obs_task`) | `PS-OBS-Court1` | `PS-OBS-Court2` |

⚠️ 1호점 방송 PC 는 그대로다(한 벌 · 5000 · 4455). 아래는 2호점 PC 에서만.

---

## A. 대회 날(토요일) — OBS 에서 직접 켠다

대회 앱엔 방송을 켜는 기능이 없다(자동 켜기·끄기는 리그 태블릿만). 대회는 OBS [방송 시작]/[방송 중단]으로.

1. **OBS 두 개**: 아래 B-1 처럼 포터블 OBS 두 벌을 만든다(같은 OBS 를 `--multi` 로 두 번 띄우는 것보다 낫다 — 설정·WebSocket 포트가 섞이지 않는다).
2. **각 OBS**
   - 설정 › 비디오: 1920×1080 · 30fps · 바이큐빅
   - 설정 › 방송: YouTube - RTMPS · **그 코트의 스트림 키**(유튜브 스튜디오에서 키 2개)
   - 설정 › 출력(고급): 하드웨어 인코더(NVENC/QuickSync, 없으면 x264 veryfast) · 6000 Kbps CBR · 키프레임 2초.
     PC 가 버벅이면 둘 다 1280×720 · 4500 Kbps.
   - 소스: 미디어 소스(그 코트 카메라 — '로컬 파일' 해제 · `rtsp://아이디:비번@카메라IP:554/경로` · 재연결 2초 · 하드웨어 디코딩 끔)
     + 브라우저 소스(1920×1080 · 카메라보다 위) = 그 코트의 OBS 점수판 주소.
3. **점수판 주소**: `https://padelociety.github.io/ps-scoreboard/courts.html` 에서 PSA 코트마다 OBS·TV 주소를 복사(`…/obs.html?court=<코트 id>`).
4. **대회 태블릿**: 대회 앱 대진표 위 **[📍 이 태블릿 코트]** 에서 그 태블릿의 코트를 고른다 → 그 코트 경기만 보이고, 라이브 점수가 그 코트 점수판으로 간다.
   PS Control 을 쓰면 ⚙ 설정 'Court · 이 기기 코트' 도 같은 코트로.
5. 시험: [방송 시작] → 유튜브 스튜디오 '수신 중 · 좋음' · OBS 아래 상태 줄의 빨간 프레임 손실이 계속 오르지 않는지.

---

## B. 리그 — 1호점처럼 태블릿이 방송을 켜고 끈다

리그 태블릿에서 [매치 시작] → 방송 서버가 유튜브에 그 경기 방송(제목·썸네일·스트림 키)을 만들고 OBS 를 켠다 · 저장하면 끈다.
**스트림 키를 손으로 넣지 않는다**(경기마다 서버가 만든다). ⚠️ 한 PC 에서 두 벌은 처음이다 — 대회 날 말고 평일에 시험한다.

### B-1. 포터블 OBS 두 벌
1. OBS 공식 사이트에서 **zip** 판을 받아 `C:\OBS-court1`, `C:\OBS-court2` 에 각각 푼다.
2. 두 폴더 맨 위에 빈 파일 **`portable_mode.txt`** 를 만든다(그러면 설정이 그 폴더 안 `config\obs-studio` 에 따로 저장된다).
3. 각각 `bin\64bit\obs64.exe` 로 띄워 A-2 처럼 설정(방송 탭의 스트림 키는 비워 둬도 된다 — 서버가 넣는다).
4. 도구 › WebSocket 서버 설정: 켬 · 포트 **4455 / 4456** · 비밀번호(각각 메모).
5. 설정 › 출력 › 리플레이 버퍼: 하이라이트를 쓰면 켬(최대 60초 이상).
6. 작업 스케줄러에 OBS 띄우는 작업 두 개(로그온 시):
   `PS-OBS-Court1` = `C:\OBS-court1\bin\64bit\obs64.exe --startreplaybuffer --disable-shutdown-check`(시작 위치 `C:\OBS-court1\bin\64bit`) · `PS-OBS-Court2` 같은 모양.

### B-2. 방송 서버 두 벌
1. PS-rank 를 두 번 받는다: `git clone https://github.com/padelociety/PS-rank C:\dev\PS-rank-court1` · `…-court2`.
   `pip install -r requirements.txt`(한 번이면 둘 다 쓴다).
2. 각 폴더에 `streaming_config.json.example` → `config.json` 복사 후 고친다:
   - `server.port`: 5000 / 5001
   - `obs.port`: 4455 / 4456 · `obs.password`: B-1-4 의 비밀번호
   - `obs.obs_task`: `PS-OBS-Court1` / `PS-OBS-Court2`
   - `obs.config_dir`: `C:\\OBS-court1\\config\\obs-studio` / `…court2…` (포터블이라 기본 경로 `%APPDATA%` 가 아니다)
   - `control_auth.center_id`: **PSA 센터 id**(24자리 — 웹어드민 센터 화면 주소 또는 `courts.html`)
   - 유튜브 제목·카테고리 등 나머지는 1호점 `config.json` 과 같게.
3. 유튜브 연결: 1호점 방송 PC 의 `client_secrets.json` 을 두 폴더에 복사 → 각 폴더에서 한 번 `python stream_server.py` 를 띄워 브라우저 로그인(같은 채널) — `youtube_token.pickle` 이 생긴다.
   (1호점의 `youtube_token.pickle` 을 복사해도 된다 — 같은 채널이면.)
4. 작업 스케줄러에 서버 두 개(로그온 시) — **`run_stream_server.ps1` 로 띄운다**(로그가 `logs\stream_server_날짜.log` 에 남고, 서버가 죽으면 10초 뒤 다시 켠다).
   `python stream_server.py` 를 직접 걸면 로그가 어디에도 안 남는다(2026-12-16 PSA — 라이브 실패 이유를 못 찾았다). 관리자 PowerShell:
   ```
   foreach ($n in 1,2) {
     $dir = "C:\dev\PS-rank-court$n"
     $a = New-ScheduledTaskAction -Execute powershell.exe -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$dir\setup\run_stream_server.ps1`" -RepoDir `"$dir`""
     $t = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
     $s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
     Register-ScheduledTask -TaskName "PS-StreamServer-Court$n" -Action $a -Trigger $t -Settings $s -User "$env:USERDOMAIN\$env:USERNAME" -RunLevel Highest -Force
   }
   ```
   예전에 `python stream_server.py` 로 걸어 둔 작업은 **사용 안 함**으로 바꾸고(둘이 같은 포트를 잡으려 다툰다) 떠 있는 서버 창을 닫은 뒤 `Start-ScheduledTask PS-StreamServer-Court1`·`…Court2` — 방송 중엔 하지 말 것.
   로그 보기: `Get-Content C:\dev\PS-rank-court1\logs\stream_server_*.log -Tail 50` · 마지막 라이브 시작 실패는 `http://localhost:5000/health` 의 `last_start_error` 에도 있다.
5. 방화벽: 인바운드 TCP 5000·5001 허용(태블릿이 같은 와이파이에서 붙는다).

### B-3. 태블릿(코트마다)
1. **고정 주소를 붙인다 → `ADD_CENTER_BROADCAST.md`**(DNS · 터널 · VPS 등록 — 그 뒤 태블릿은 `https://psa1.padelsociety.co.kr` / `psa2` 를 연다 · 앱 설치 가능).
   붙이기 전·인터넷이 끊겼을 때 예비: 태블릿 크롬에서 **`http://<PC IP>:5000`**(코트 1) / **`:5001`**(코트 2)을 연다 — 방송 서버가 태블릿 페이지를 직접 준다(같은 출처라 따로 주소를 안 넣는다).
   PC IP 는 서버 창 첫 줄 '테블릿에서:' 에 찍힌다. 공유기에서 PC IP 를 고정해 둔다.
2. 운영자 로그인: **PSA 에 묶인 코트 태블릿 계정**(아래 B-4).
3. ⚙ 설정 › **이 태블릿 자리 — 센터 · 코트**: 아카데미 · 코트 1(또는 2) → 그 센터·코트의 리그 매치만 보인다(코트 미정 매치는 칩으로 같이).
4. 점수판: 리그 태블릿은 '이 태블릿 자리' 의 코트 칸으로 점수를 보낸다(c24) — OBS 의 브라우저 소스가 같은 코트 주소면 끝.

### B-4. 코트 태블릿 계정을 PSA 에 묶기(서버에서 한 번)
태블릿 계정(league_operator)은 **묶인 센터의 리그만** 운영한다. 1호점 계정을 같이 쓰면 두 센터에 다 묶어도 되고(자리 고르기가 가른다), 따로 만들면 PSA 만 묶는다.
```
node scripts/operator_centers.js                                   # 지금 묶인 센터 보기(읽기만)
node scripts/operator_centers.js --email <태블릿 계정> --set <PSA 센터 id>[,<1호점 id>] --apply
```

### B-5. 확인
- `http://localhost:5000/health` · `:5001/health` 가 둘 다 뜨고 `obs` 연결이 true.
- 코트 1 태블릿에서 [매치 시작] → `C:\OBS-court1` OBS 만 방송 시작 · 유튜브에 그 경기 방송이 생긴다. 코트 2 도 따로.
- 두 코트를 **동시에** 켜 보고 PC 부담(OBS 상태 줄 · 작업 관리자 CPU/GPU)을 본다 — 버벅이면 720p.

### 알고 둔 것
- `setup/setup_livestream_pc.ps1`·`check_livestream_pc.ps1` 은 한 벌(5000·4455·`PS-OBS-Studio`) 기준이다 — 두 벌은 위 순서대로 손으로.
- `obs.padelsociety.co.kr` 터널은 1호점 PC 하나만 가리킨다. 2호점은 코트마다 고정 주소(`psa1`·`psa2.padelsociety.co.kr`)를 붙인다 — **`ADD_CENTER_BROADCAST.md`**(2026-12-15 키트). 붙이면 밖에서도(폰으로) 그 주소를 열어 운영자 로그인 뒤 쓸 수 있다.
- PS-rank 를 고치면 두 폴더 모두 `git pull` + 서버 재시작(방송 중 금지).
