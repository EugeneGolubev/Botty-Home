# Botty Home S12: агент состояния ПК для дашборда HA. Без прав администратора. Из папки репозитория:
#   powershell -ExecutionPolicy Bypass -File monitoring\windows\install-status.ps1 -Allow "<IP berry>,<IP berry Wi-Fi>"
# Что делает:
#   1) копирует botty_status.py в %USERPROFILE%\botty-status (не AppData, TS-008);
#   2) status.json создает из config\n03-pc.example.json (другой ПК: -Template n04-pc2.example.json) с новым токеном, если его нет (токен печатается один раз);
#   3) регистрирует задачу «Botty Status»: старт при входе, перезапуск при падении, без окна (pythonw);
#   4) запускает задачу и проверяет /health.
# Брандмауэр (TCP 8300 только с berry) — отдельно, от администратора: monitoring\windows\firewall-status.ps1.
# Откат: monitoring\windows\uninstall-status.ps1
param([Parameter(Mandatory = $true)][string]$Allow, [string]$Template = 'n03-pc.example.json')
$ErrorActionPreference = 'Stop'
$me = [Security.Principal.WindowsIdentity]::GetCurrent().Name   # по SSH USERDOMAIN = WORKGROUP
$dir = Join-Path $env:USERPROFILE 'botty-status'
New-Item -ItemType Directory -Force $dir | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot '..\botty_status.py'), (Join-Path $PSScriptRoot '..\botty_activity.py') $dir
$cfg = Join-Path $dir 'status.json'
$py = (& py -3 -c "import sys; print(sys.executable)").Trim()
$pyw = $py -replace 'python\.exe$', 'pythonw.exe'
if (-not (Test-Path $pyw)) { throw "Не найден $pyw" }
if (-not (Test-Path $cfg)) {
    $src = Join-Path $PSScriptRoot "..\config\$Template"
    $code = @'
import json, secrets, sys
src, dst, allow = sys.argv[1:4]
c = json.load(open(src, encoding="utf-8"))
c["token"] = secrets.token_urlsafe(32)
c["allow"] = [a.strip() for a in allow.split(",") if a.strip()]
json.dump(c, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("TOKEN (один раз, в secrets.yaml HA):", c["token"])
'@
    $tmp = Join-Path $dir 'make_config.py'   # не -c: PowerShell 5.1 портит кавычки в аргументах
    Set-Content -Path $tmp -Value $code -Encoding UTF8
    & $py $tmp $src $cfg $Allow
    Remove-Item $tmp
    # только владелец и SYSTEM
    icacls $cfg /inheritance:r /grant:r "${me}:(R,W)" "*S-1-5-18:(R)" | Out-Null
} else { Write-Host "$cfg уже есть — не трогаю." }

$name = 'Botty Status'
$action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$dir\botty_status.py`" `"$cfg`"" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description 'Botty Home S12: агент состояния ПК для дашборда HA (порт 8300). ADR-018.' -Force | Out-Null
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $name
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Seconds 1
    try { $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8300/health' -TimeoutSec 2; Write-Host "Агент работает: $($h.host)"; exit 0 } catch {}
}
Write-Warning 'Агент не ответил за 15 с: проверьте & py -3 botty_status.py status.json --once'
exit 1
