# PS 방송 서버 재시작 - 라이브가 안 될 때 바탕화면에서 더블클릭 (restart_stream.bat 이 이 파일을 부른다)
# 하는 일: OBS 가 꺼져 있으면 켜고 -> stream_server 만 껐다 켜고 -> /health 로 살아났는지 확인해서 알려 준다.
# 방송 중이면(streaming=True) 재시작하면 방송이 끊기므로 YES 를 직접 쳐야만 진행한다.
# (Windows PowerShell 5.1 이 한글을 읽도록 UTF-8 BOM 으로 저장한다 - 편집기에서 BOM 을 지우지 말 것)
$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot
function Say($m, $c = 'White') { Write-Host $m -ForegroundColor $c }
function Get-Health { try { Invoke-RestMethod -Uri 'http://127.0.0.1:5000/health' -TimeoutSec 4 } catch { $null } }

Say '=== PS 방송 서버 재시작 ===' 'Cyan'

$h = Get-Health
if ($h -and $h.streaming) {
  Say '지금 방송 중이에요! 재시작하면 방송이 끊기고 유튜브 방송이 끝나요.' 'Red'
  $a = Read-Host '재시작하려면 YES 를 입력하세요 (그냥 Enter = 취소)'
  if ($a -ne 'YES') { Say '취소했어요. 아무것도 바꾸지 않았어요.' 'Yellow'; Read-Host 'Enter 를 누르면 닫혀요'; exit }
}

# 1) OBS - 꺼져 있으면 켠다
if (-not (Get-Process -Name obs64 -ErrorAction SilentlyContinue)) {
  Say '[1/3] OBS 가 꺼져 있어서 켜는 중...' 'Yellow'
  Start-ScheduledTask -TaskName PS-OBS-Studio
  for ($i = 0; $i -lt 30 -and -not (Get-Process -Name obs64 -ErrorAction SilentlyContinue); $i++) { Start-Sleep -Seconds 1 }
  Start-Sleep -Seconds 12   # OBS 웹소켓이 준비될 때까지
} else {
  Say '[1/3] OBS 켜져 있음' 'Green'
}

# 2) stream_server 만 껐다 켠다 (다른 python 은 건드리지 않는다)
Say '[2/3] 방송 서버를 껐다 켜는 중...' 'Yellow'
Stop-ScheduledTask -TaskName PS-StreamServer -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -like '*stream_server.py*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName PS-StreamServer

# 3) 살아났는지 확인 (최대 40초)
Say '[3/3] 서버가 뜨길 기다리는 중 (최대 40초)...' 'Yellow'
$ok = $false
for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Seconds 1
  $h = Get-Health
  if ($h -and $h.ok) { $ok = $true; break }
}
if ($ok) {
  for ($i = 0; $i -lt 15 -and -not $h.buffer_ready; $i++) { Start-Sleep -Seconds 1; $h = Get-Health }   # 리플레이 버퍼 준비
}

Write-Host ''
if ($ok -and $h.buffer_ready) {
  Say '[OK] 방송 서버 정상 - 이제 태블릿에서 라이브를 다시 눌러 보세요.' 'Green'
} elseif ($ok) {
  Say '[주의] 서버는 떴는데 리플레이 버퍼가 아직 안 켜졌어요(하이라이트 버튼 불가). OBS 를 확인하세요.' 'Yellow'
  Say '        OBS 도구 > WebSocket 서버 설정, 그리고 리플레이 버퍼가 켜져 있는지 보세요.' 'Yellow'
} else {
  Say '[실패] 방송 서버가 40초 안에 안 떴어요. 아래 로그 마지막 줄을 알려 주세요.' 'Red'
  $log = Get-ChildItem -Path (Join-Path $repo 'logs') -Filter 'stream_server_*.log' -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
  if ($log) { Say ('--- ' + $log.FullName) 'Gray'; Get-Content -Path $log.FullName -Tail 25 }
  else { Say '로그 파일을 못 찾았어요.' 'Red' }
}
Write-Host ''
Read-Host 'Enter 를 누르면 닫혀요'
