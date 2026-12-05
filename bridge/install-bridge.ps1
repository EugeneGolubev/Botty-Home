# Botty Home: установка моста подписок на ПК (S06). Без прав администратора.
# Запуск из папки репозитория:
#   powershell -ExecutionPolicy Bypass -File bridge\install-bridge.ps1 -Allow "<IP Pi с HA>,<IP Pi с диспетчером>"
# Что делает:
#   1) копирует botty_bridge.py в %LOCALAPPDATA%\botty-bridge;
#   2) если bridge.env нет — создает его со случайным токеном (токен не выводится) и закрывает доступ всем, кроме текущего пользователя;
#   3) регистрирует задачу Планировщика «Botty Bridge»: старт при входе пользователя, перезапуск при падении;
#   4) запускает задачу и проверяет /health.
# Откат: bridge\uninstall-bridge.ps1
param(
    [Parameter(Mandatory = $true)][string]$Allow,
    [int]$Port = 8200
)
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:LOCALAPPDATA 'botty-bridge'
New-Item -ItemType Directory -Force $dir | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot 'botty_bridge.py') (Join-Path $dir 'botty_bridge.py')

$envFile = Join-Path $dir 'bridge.env'
if (-not (Test-Path $envFile)) {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    @(
        "# Botty Home bridge (S06). Секрет: не коммитить, не пересылать в чат.",
        "BRIDGE_TOKEN=$token",
        "BRIDGE_ALLOW=$Allow",
        "BRIDGE_PORT=$Port",
        "BRIDGE_TIMEOUT=90",
        "CLAUDE_MODEL=sonnet",
        "CODEX_MODEL=gpt-6-luna",
        "GEMINI_MODEL=",
        "BRIDGE_PROVIDERS=claude,chatgpt,gemini"
    ) | Set-Content -Encoding utf8 $envFile
    Remove-Variable token
    icacls $envFile /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
    Write-Host "Создан $envFile (токен внутри, на экран не выводится)."
} else {
    Write-Host "$envFile уже есть — не трогаю."
}

$py = (& py -3 -c "import sys; print(sys.executable)").Trim()
$pyw = $py -replace 'python\.exe$', 'pythonw.exe'
if (-not (Test-Path $pyw)) { throw "Не найден $pyw" }

$name = 'Botty Bridge'
$action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$dir\botty_bridge.py`"" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description 'Botty Home: мост к подпискам (claude -p, codex exec, agy -p). S06, ADR-013.' -Force | Out-Null
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $name
Start-Sleep -Seconds 3
try {
    $h = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 5
    Write-Host "Мост работает: providers = $($h.providers -join ', ')"
} catch {
    Write-Warning "Мост не ответил на /health. Смотрите $dir\bridge.log"
}
