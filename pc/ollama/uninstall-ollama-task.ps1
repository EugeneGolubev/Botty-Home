# Botty Home: откат автозапуска Ollama (S05). Модели и %USERPROFILE%\botty-ollama не удаляет.
$ErrorActionPreference = 'Continue'
Stop-ScheduledTask -TaskName 'Botty Ollama' -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'Botty Ollama' -Confirm:$false -ErrorAction SilentlyContinue
Get-Process 'ollama' -ErrorAction SilentlyContinue | Stop-Process -Force
$bak = Join-Path $env:USERPROFILE 'botty-ollama\backup\Ollama.lnk'
if (Test-Path $bak) { Move-Item -Force $bak (Join-Path ([Environment]::GetFolderPath('Startup')) 'Ollama.lnk'); Write-Host 'Ярлык Ollama возвращен в автозагрузку.' }
Write-Host 'Задача «Botty Ollama» удалена.'
