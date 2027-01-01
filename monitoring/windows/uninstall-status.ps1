# Botty Home S12: откат агента состояния ПК. Конфиг с токеном удаляется только с -Purge.
param([switch]$Purge)
$name = 'Botty Status'
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.CommandLine -like '*botty_status.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
$dir = Join-Path $env:USERPROFILE 'botty-status'
if ($Purge) { Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue } else { Remove-Item -Force (Join-Path $dir 'botty_status.py'), (Join-Path $dir 'botty_activity.py') -ErrorAction SilentlyContinue }
Write-Host 'Задача «Botty Status» удалена. Правило брандмауэра снимает администратор (см. firewall-status.ps1).'
