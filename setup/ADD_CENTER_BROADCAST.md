# 가맹점 코트에 방송 주소 붙이기 — `https://psa1.padelsociety.co.kr`

2026-12-15 · 사용자 *"체인점도 운영해야하는데 제일 쉽고 간단하면서 제일 안전하고 확실한 방법으로"* · *"키트 만들어줘"*.

1호점이 `https://obs.padelsociety.co.kr` 로 쓰는 것과 **같은 방식**을 코트마다 하나씩 붙인다.
태블릿은 PC IP(`http://192.168.x.x:5000`) 대신 **고정 주소 하나**를 연다 — 인증서(https)가 진짜라 앱 설치·로그인이 그대로 되고,
와이파이가 바뀌거나 PC IP 가 바뀌어도 상관없다. PC 는 밖으로 **나가는** 연결(SSH 22번)만 쓴다 — 공유기·방화벽에 구멍을 안 뚫는다.

```
태블릿 ──https──▶ psa1.padelsociety.co.kr (VPS nginx · 인증서)
                     ├─ /api/  → Playus 백엔드
                     └─ 그 외  → VPS 127.0.0.1:5011 ◀──(역 SSH 터널)── PSA 방송 PC stream_server :5000
PC 가 꺼져 있으면 → VPS 에 둔 태블릿 페이지 복사본(점수 입력·순위는 됨 · 방송 켜기·하이라이트만 안 됨)
```

## 포트 표 (VPS 쪽 — 겹치면 안 된다)

| 주소 | 센터 · 코트 | PC 폴더 · 방송 서버 포트 | VPS 포트 |
|---|---|---|---|
| `obs.padelsociety.co.kr` | 1호점 (김포) | `C:\dev\PS-rank` · 5000 | **5001** (손으로 만든 것 · 이 키트 밖) |
| `psa1.padelsociety.co.kr` | 아카데미 코트 1 | `C:\dev\PS-rank-court1` · 5000 | **5011** |
| `psa2.padelsociety.co.kr` | 아카데미 코트 2 | `C:\dev\PS-rank-court2` · 5001 | **5012** |
| (다음 센터) | | | 5013 ~ 5099 |

VPS 의 실제 목록: `ssh root@62.72.56.88 "ps-court-host --list"` (등록부 `/etc/ps-court-hosts.tsv`).

---

## 순서 (PSA 예시 · 코트 둘)

### 1. DNS — 주소 만들기 (도메인 관리 화면 · 한 번)
`obs` 레코드가 있는 곳(padelsociety.co.kr DNS 관리)에서 **A 레코드** 두 개:

| 이름 | 종류 | 값 |
|---|---|---|
| `psa1` | A | `62.72.56.88` |
| `psa2` | A | `62.72.56.88` |

⚠️ 맨 위 도메인(`padelsociety.co.kr` · `www`)은 Vercel 홈페이지다 — **건드리지 않는다.** 와일드카드(`*`)도 만들지 않는다(코트마다 한 줄이 가장 단순하고 안전하다).
몇 분 뒤 PC 에서 `nslookup psa1.padelsociety.co.kr` 가 `62.72.56.88` 이면 다음으로.

### 2. PSA 방송 PC — 터널 만들기 (관리자 PowerShell)
`SETUP_TWO_COURTS_ONE_PC.md` 의 B 단계(방송 서버 두 벌)가 끝나 있어야 한다.
```powershell
cd C:\dev\PS-rank-court1
git pull --ff-only
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\add_court_tunnel.ps1 -Name psa1 -LocalPort 5000 -VpsPort 5011
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\add_court_tunnel.ps1 -Name psa2 -LocalPort 5001 -VpsPort 5012
```
- 이 PC 의 열쇠(`%USERPROFILE%\.ssh\ps_court_tunnel_ed25519`)를 만들고(두 코트가 같이 쓴다), 작업 스케줄러에 `PS-Court-Tunnel-psa1` · `PS-Court-Tunnel-psa2`(로그온 시 · 숨김 · 끊기면 5초 뒤 다시)를 넣는다.
- 끝에 **노란 글씨로 데스크톱에서 칠 한 줄**이 나온다(`ssh root@62.72.56.88 "ps-court-host psa1 5011 'ssh-ed25519 AAAA… ps-court-tunnel'"`). 두 번째(psa2) 줄도 같은 열쇠다. 그대로 복사해 둔다.

### 3. 데스크톱 — VPS 에 등록 (root ssh 가 되는 PC)
처음 한 번만, playus 폴더에서 VPS 스크립트를 올린다:
```powershell
scp deploy/court_host/add_court_host.sh root@62.72.56.88:/usr/local/sbin/ps-court-host
ssh root@62.72.56.88 'sed -i "s/\r$//" /usr/local/sbin/ps-court-host && chmod 755 /usr/local/sbin/ps-court-host'
```
그다음 2번에서 복사한 줄을 코트마다:
```powershell
ssh root@62.72.56.88 "ps-court-host psa1 5011 'ssh-ed25519 AAAA…(PC 가 찍어 준 그대로)… ps-court-tunnel'"
ssh root@62.72.56.88 "ps-court-host psa2 5012"        # 같은 열쇠면 생략해도 된다(psa1 때 받은 열쇠를 쓴다)
```
스크립트가 하는 일: DNS 확인 → 열쇠를 **그 포트만 열 수 있게** 등록(`obstunnel` 계정 · 셸 없음) → nginx 주소 → 인증서(certbot) → nginx 다시 읽기.
끝에 `OK https://psa1.padelsociety.co.kr …` 와 `tunnel: UP` 이 보이면 성공. 다시 돌려도 같은 결과다(고칠 게 있으면 그냥 다시 돌린다).

### 4. 확인 (PSA PC)
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\add_court_tunnel.ps1 -Name psa1 -LocalPort 5000 -Test
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\add_court_tunnel.ps1 -Name psa2 -LocalPort 5001 -Test
```
`stream_server JSON. Tunnel works.` 이면 끝. `HTML = VPS fallback` 이면 터널이 안 붙은 것 — 3번 등록을 했는지, 작업(`Get-ScheduledTask PS-Court-Tunnel-*`)이 '실행 중' 인지 본다.

### 5. 태블릿 (코트마다)
1. 크롬으로 **`https://psa1.padelsociety.co.kr`**(코트 1) · **`https://psa2.padelsociety.co.kr`**(코트 2)을 연다.
2. 크롬 메뉴 › **앱 설치**(홈 화면에 추가) — 다음부터 아이콘으로 연다.
3. ⚙ 설정: 운영자 로그인(PSA 에 묶인 태블릿 계정) · **이 태블릿 자리 — 아카데미 · 코트 1/2**.
4. 예전에 `http://PC-IP:5000` 으로 설치한 아이콘은 지운다(주소가 다르면 로그인·자리가 따로 저장된다).

---

## 알고 둘 것
- **PC 의 방화벽 규칙(인바운드 5000·5001)은 그대로 둬도 된다** — 같은 와이파이에서 `http://PC-IP:5000` 으로 여는 예비 길로 남는다. 태블릿은 이제 PC IP 를 몰라도 된다.
- **PC 가 꺼지면** 주소는 그대로 열린다(VPS 의 페이지 복사본) — 점수 입력·매치·순위는 되고, 방송 켜기·하이라이트만 '스트리밍 서버 꺼짐'. PC 가 켜지면(로그온) 터널이 저절로 다시 붙는다 — **자동 로그온**을 켜 두자(`SETUP_LIVESTREAM_PC.md`).
- **안전**: 열쇠는 VPS 에서 `restrict,port-forwarding,permitlisten="127.0.0.1:5011"` 로 묶인다 — 이 열쇠로는 셸도 안 되고 다른 포트도 못 연다. 방송을 켜고 끄는 요청은 지금처럼 **운영자 로그인**이 있어야 된다(nginx 가 붙이는 머리 때문에 바깥 요청을 'PC 에서 직접' 으로 착각하지 않는다).
- 1호점 `obs` 의 열쇠·설정은 이 키트가 **안 건드린다**(1호점 열쇠를 다른 센터에 다시 쓰려 하면 스크립트가 멈춘다 — PC 마다 열쇠 따로).
- 코트를 없앨 때: PC 에서 `add_court_tunnel.ps1 -Name psa2 -Remove` → 데스크톱에서 `ssh root@62.72.56.88 "ps-court-host --remove psa2"`.
- 폰 예약앱 '방송 상태'(5.81)는 아직 1호점(`STREAM_PC_URL`) 하나만 본다 — 센터별 방송 상태는 다음 단계.
- 막힐 때: `remote port forwarding failed for listen port 5011` = VPS 에 죽은 옛 터널이 포트를 잡고 있다 → 1~2분 기다리거나 VPS `ss -tlnp | grep 5011`. `Permission denied (publickey)` = 3번 등록 전이거나 다른 열쇠.
