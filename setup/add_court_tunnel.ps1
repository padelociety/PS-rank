#requires -Version 5.1
<#
  Center broadcast PC -> VPS reverse tunnel for one court (franchise kit).

  https://<Name>.padelsociety.co.kr  ->  VPS nginx  ->  VPS 127.0.0.1:<VpsPort>
      <- ssh -R (this script's task) <-  this PC stream_server 127.0.0.1:<LocalPort>

  Same idea as the 1st center's OBS-VPS-Tunnel (obs_tunnel\obs_tunnel.ps1), one task per court.
  Step-by-step for people: setup\ADD_CENTER_BROADCAST.md (Korean).

  RUN AS ADMINISTRATOR (in the PS-rank folder):
    powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\add_court_tunnel.ps1 -Name psa1 -LocalPort 5000 -VpsPort 5011
    powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\add_court_tunnel.ps1 -Name psa2 -LocalPort 5001 -VpsPort 5012
    ... -Name psa1 -Test       check https://psa1.padelsociety.co.kr/health
    ... -Name psa1 -Remove     remove this court's task

  - One key per PC (shared by all its courts): %USERPROFILE%\.ssh\ps_court_tunnel_ed25519 (no passphrase).
    Not the 1st center key (obs_tunnel_ed25519) - the VPS script refuses a key that is already used elsewhere.
  - The VPS only lets this key open 127.0.0.1:<VpsPort> (restrict,port-forwarding,permitlisten) - no shell.
  - Task name: PS-Court-Tunnel-<Name>, at logon, hidden, reconnects 5s after a drop.
  - Safe to re-run.
  (ASCII only - Windows PowerShell 5.1 misreads non-ASCII without a BOM.)
  (Parameter is -Name, not -Host: $Host is a read-only PowerShell variable.)
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Name,
  [int]$LocalPort = 0,
  [int]$VpsPort = 0,
  [switch]$Remove,
  [switch]$Test,
  [string]$VpsHost = "62.72.56.88",
  [string]$VpsUser = "obstunnel",
  [string]$Domain = "padelsociety.co.kr"
)

$ErrorActionPreference = "Stop"

function Ok($m)   { Write-Host "  [ok] $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  [!!] $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host "  [x]  $m" -ForegroundColor Red; exit 1 }

$Name = $Name.Trim().ToLower()
if ($Name -notmatch '^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$') { Fail "bad -Name '$Name' (a-z 0-9 - only, e.g. psa1)" }
if ($Name -eq 'obs') { Fail "'obs' is the 1st center (obs_tunnel). Pick another name." }

$FullHost = "$Name.$Domain"
$TaskName = "PS-Court-Tunnel-$Name"
$SshDir   = Join-Path $env:USERPROFILE ".ssh"
$KeyPath  = Join-Path $SshDir "ps_court_tunnel_ed25519"
$LoopDir  = Join-Path $env:ProgramData "PS-court-tunnel"
$LoopPath = Join-Path $LoopDir "court_tunnel_loop.ps1"

function Stop-CourtSsh([int]$port) {
  if ($port -le 0) { return }
  Get-CimInstance Win32_Process -Filter "Name='ssh.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*127.0.0.1:${port}:127.0.0.1:*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Port-OfTask {
  $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if (-not $t) { return 0 }
  $m = [regex]::Match(($t.Actions | Select-Object -First 1).Arguments, '-VpsPort (\d+)')
  if ($m.Success) { return [int]$m.Groups[1].Value }
  return 0
}

# ------------------------------------------------------------------ -Test
if ($Test) {
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  if ($t) { Ok "task $TaskName : $($t.State)" } else { Warn "task $TaskName not registered" }
  if ($LocalPort -gt 0) {
    try {
      $r = Invoke-WebRequest "http://127.0.0.1:$LocalPort/health" -UseBasicParsing -TimeoutSec 5
      Ok "local stream_server :$LocalPort answers ($($r.StatusCode))"
    } catch { Warn "local stream_server :$LocalPort does not answer - start it first" }
  }
  try {
    $r = Invoke-WebRequest "https://$FullHost/health" -UseBasicParsing -TimeoutSec 10
    $body = [string]$r.Content
    if ($body.TrimStart().StartsWith('{')) {
      Ok "https://$FullHost/health -> stream_server JSON. Tunnel works."
    } else {
      Warn "https://$FullHost/health returned HTML = VPS fallback page. Tunnel is NOT connected (key registered on VPS? task running?)"
    }
  } catch {
    Warn "https://$FullHost/health failed: $($_.Exception.Message)"
    Warn "DNS record / VPS script (ps-court-host $Name ...) done?"
  }
  exit 0
}

# Admin check (task with RunLevel Highest needs it)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Fail "run PowerShell as Administrator" }

# ------------------------------------------------------------------ -Remove
if ($Remove) {
  $port = Port-OfTask
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Ok "task removed: $TaskName"
  } else {
    Warn "task $TaskName was not registered"
  }
  Stop-CourtSsh $port
  Write-Host ""
  Write-Host "  The key stays (other courts may use it). On the desktop, also remove it from the VPS:"
  Write-Host "    ssh root@$VpsHost `"ps-court-host --remove $Name`""
  exit 0
}

# ------------------------------------------------------------------ add / update
if ($LocalPort -lt 1024 -or $LocalPort -gt 65535) { Fail "-LocalPort is the stream_server port of this court (config.json server.port, e.g. 5000)" }
if ($VpsPort -lt 5011 -or $VpsPort -gt 5099) { Fail "-VpsPort must be 5011-5099 (5001 = 1st center). See ADD_CENTER_BROADCAST.md port table." }

if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
  Fail "OpenSSH client missing: Settings > System > Optional features > Add > OpenSSH Client"
}

Write-Host ""
Write-Host "== $FullHost : this PC 127.0.0.1:$LocalPort  ->  VPS 127.0.0.1:$VpsPort" -ForegroundColor Cyan

# 1) key (shared by all courts of this PC)
if (-not (Test-Path $SshDir)) { New-Item -ItemType Directory -Path $SshDir -Force | Out-Null }
if (Test-Path $KeyPath) {
  Ok "key exists: $KeyPath"
} else {
  # cmd /c form, same as setup_livestream_pc.ps1 - empty passphrase quoting is unreliable through PowerShell.
  cmd /c "ssh-keygen -t ed25519 -f ""$KeyPath"" -N """" -C ps-court-tunnel" | Out-Null
  if (-not (Test-Path $KeyPath)) { Fail "ssh-keygen failed" }
  Ok "new key: $KeyPath"
}
$pub = (Get-Content "$KeyPath.pub" -Raw).Trim()

# 2) reconnect loop (one copy for all courts, outside the repo so moving the repo does not break it)
if (-not (Test-Path $LoopDir)) { New-Item -ItemType Directory -Path $LoopDir -Force | Out-Null }
$loop = @'
# Written by PS-rank setup\add_court_tunnel.ps1 - do not edit, re-run that script.
param([int]$LocalPort, [int]$VpsPort, [string]$Key, [string]$Target)
while ($true) {
  $t = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
  Write-Host "[$t] connecting  127.0.0.1:$LocalPort -> $Target 127.0.0.1:$VpsPort"
  ssh -N -T -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes -o StrictHostKeyChecking=accept-new -o BatchMode=yes -i "$Key" -R "127.0.0.1:${VpsPort}:127.0.0.1:${LocalPort}" "$Target"
  Start-Sleep -Seconds 5
}
'@
Set-Content -Path $LoopPath -Value $loop -Encoding ASCII
Ok "loop script: $LoopPath"

# 3) task (AtLogOn like OBS-VPS-Tunnel: key lives in this user's profile; pair with auto sign-in)
$oldPort = Port-OfTask
if ($oldPort -gt 0) {
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Stop-CourtSsh $oldPort
}
$user = "$env:USERDOMAIN\$env:USERNAME"
$argLine = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$LoopPath`" -LocalPort $LocalPort -VpsPort $VpsPort -Key `"$KeyPath`" -Target $VpsUser@$VpsHost"
$a = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argLine
$t = New-ScheduledTaskTrigger -AtLogOn -User $user
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
       -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
       -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $a -Trigger $t -Settings $s `
  -User $user -RunLevel Highest -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Ok "task registered and started: $TaskName (user $user)"

# 4) what to run on the desktop
Write-Host ""
Write-Host "  ---------- PUBLIC KEY of this PC ----------" -ForegroundColor Yellow
Write-Host "  $pub"
Write-Host "  -------------------------------------------" -ForegroundColor Yellow
Write-Host ""
Write-Host "  On the DESKTOP (has root ssh to the VPS), run this ONE line:" -ForegroundColor Yellow
Write-Host "    ssh root@$VpsHost `"ps-court-host $Name $VpsPort '$pub'`""
Write-Host ""
Write-Host "  (first time only, install the VPS script from the playus repo on the desktop:"
Write-Host "    scp deploy/court_host/add_court_host.sh root@${VpsHost}:/usr/local/sbin/ps-court-host"
Write-Host "    ssh root@$VpsHost `"sed -i 's/\r`$//' /usr/local/sbin/ps-court-host && chmod 755 /usr/local/sbin/ps-court-host`")"
Write-Host ""
Write-Host "  Then check here:"
Write-Host "    powershell -NoProfile -ExecutionPolicy Bypass -File .\setup\add_court_tunnel.ps1 -Name $Name -LocalPort $LocalPort -Test"
