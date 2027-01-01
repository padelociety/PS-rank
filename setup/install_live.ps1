#requires -Version 5.1
<#
  Playus 방송 PC 설치 (2026-12-30)

  웹어드민 › 방송 PC › [설치 파일 받기] 로 받은 .bat 가 이걸 내려받아 관리자 권한으로 부른다:
    powershell -NoProfile -ExecutionPolicy Bypass -File playus_live.ps1 -Code XXXXXXXXXXXX

  프로그램 설치·전원 설정은 setup_livestream_pc.ps1 -Managed 가, 카메라·OBS·유튜브는 live_setup.py 가 한다.
  1호점·PSA 처럼 손으로 설치한 PC(C:\dev\PS-rank)에서는 멈춘다 — 그 PC 의 설정을 덮지 않는다.
  (이 파일은 UTF-8 BOM 으로 저장한다 — Windows PowerShell 5.1 이 한글을 읽게)
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Code,
  [string]$RepoDir = "C:\PlayusLive",
  [string]$Raw = "https://raw.githubusercontent.com/padelociety/PS-rank/main/setup"
)
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = 3072
$env:PYTHONUTF8 = "1"

function Stop-Install ($m) {
  Write-Host ""
  Write-Host "  [멈춤] $m" -ForegroundColor Red
  Write-Host "  화면을 사진으로 찍어 본사에 보내 주세요."
  exit 1
}
$py = Join-Path $RepoDir ".venv\Scripts\python.exe"
$cli = Join-Path $RepoDir "live_setup.py"

Write-Host ""
Write-Host "  Playus 방송 PC 설치 - 20분쯤 걸려요. 창을 닫지 마세요." -ForegroundColor Cyan

if (Get-ScheduledTask -TaskName "PS-StreamServer" -ErrorAction SilentlyContinue) {
  Stop-Install "이 PC 에는 예전 방송 프로그램이 이미 있어요."
}

# 1) 프로그램 — 설치 스크립트도 새로 받는다(다시 설치할 때 옛 파일을 쓰지 않게)
Stop-ScheduledTask -TaskName "Playus-Live-Server" -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like "*$RepoDir*stream_server.py*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$dir = Join-Path $env:TEMP "playus_live"
New-Item -ItemType Directory -Path $dir -Force | Out-Null
try { Invoke-WebRequest -UseBasicParsing "$Raw/setup_livestream_pc.ps1" -OutFile "$dir\setup_livestream_pc.ps1" }
catch { Stop-Install "설치 파일을 못 받았어요 - 인터넷을 확인해 주세요. ($($_.Exception.Message))" }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$dir\setup_livestream_pc.ps1" -Managed -RepoDir $RepoDir
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $py)) { Stop-Install "프로그램 설치가 끝나지 않았어요. 설치 파일을 한 번 더 실행해 주세요." }

# 2) 카메라 · OBS · 유튜브
& $py $cli --code $Code
if ($LASTEXITCODE -ne 0) { Stop-Install "설정이 끝나지 않았어요. 위의 안내를 보고 설치 파일을 다시 받아 실행해 주세요." }

# 3) 켜고 점검
Start-ScheduledTask -TaskName "Playus-Live-Server"
& $py $cli --check
if ($LASTEXITCODE -ne 0) { Stop-Install "점검에서 안 된 것이 있어요." }

# 4) 전원이 나갔다 들어와도 스스로 켜지게
$win = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
if ($win.AutoAdminLogon -ne "1") {
  Write-Host ""
  Write-Host "  마지막 하나 - PC 를 켜면 저절로 로그인되게 해요." -ForegroundColor Yellow
  Write-Host "  곧 뜨는 창에 이 PC 의 로그인 비밀번호를 적고 [Enable] 을 눌러 주세요."
  try {
    Invoke-WebRequest -UseBasicParsing "https://live.sysinternals.com/Autologon64.exe" -OutFile "$dir\Autologon64.exe"
    Start-Process "$dir\Autologon64.exe" -ArgumentList "/accepteula" -Wait
  } catch { Write-Host "  창을 못 열었어요. 본사에 '자동 로그인' 을 요청해 주세요." -ForegroundColor Yellow }
}
Write-Host ""
Write-Host "  설치가 끝났어요. 태블릿에서 매치를 시작하면 방송이 켜져요." -ForegroundColor Green
Write-Host "  이 PC 는 끄지 말고 켜 두세요. 웹어드민 > 방송 PC 에서 상태를 볼 수 있어요."
exit 0
