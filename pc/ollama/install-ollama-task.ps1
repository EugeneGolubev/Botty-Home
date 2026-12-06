# Botty Home: автозапуск Ollama без окна (S05). Без прав администратора. Из папки репозитория:
#   powershell -ExecutionPolicy Bypass -File pc\ollama\install-ollama-task.ps1
# Что делает:
#   1) копирует start_ollama.pyw в %USERPROFILE%\botty-ollama; ollama.env создает из примера, если его нет;
#   2) убирает ярлык трей-приложения Ollama из автозагрузки (копия в %USERPROFILE%\botty-ollama\backup);
#   3) регистрирует задачу «Botty Ollama»: старт при входе пользователя, перезапуск при падении, без окна (pythonw);
#   4) запускает задачу и проверяет /api/version.
# Откат: pc\ollama\uninstall-ollama-task.ps1
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:USERPROFILE 'botty-ollama'   # не AppData: из MSIX-приложений (Claude desktop) AppData виртуализируется, TS-008
New-Item -ItemType Directory -Force $dir, (Join-Path $dir 'backup') | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot 'start_ollama.pyw') $dir
$envFile = Join-Path $dir 'ollama.env'
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $PSScriptRoot 'ollama.env.example') $envFile; Write-Host "Создан $envFile" }
else { Write-Host "$envFile уже есть — не трогаю." }

$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'Ollama.lnk'
if (Test-Path $lnk) { Move-Item -Force $lnk (Join-Path $dir 'backup\Ollama.lnk'); Write-Host 'Ярлык Ollama убран из автозагрузки.' }
Get-Process 'ollama app', 'ollama' -ErrorAction SilentlyContinue | Stop-Process -Force

$name = 'Botty Ollama'
$py = (& py -3 -c "import sys; print(sys.executable)").Trim()
$pyw = $py -replace 'python\.exe$', 'pythonw.exe'
if (-not (Test-Path $pyw)) { throw "Не найден $pyw" }
$action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$dir\start_ollama.pyw`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description 'Botty Home S05: локальные LLM для HA и диспетчера (ollama serve). ADR-017.' -Force | Out-Null
Start-ScheduledTask -TaskName $name
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Seconds 1
    try { $v = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 2; Write-Host "Ollama работает: $($v.version)"; exit 0 } catch {}
}
Write-Warning "Ollama не ответила за 20 с, см. $dir\ollama-serve.log"
exit 1
