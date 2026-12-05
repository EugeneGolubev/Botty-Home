# Botty Home: откат моста подписок (S06). Удаляет задачу Планировщика.
# Файлы в %LOCALAPPDATA%\botty-bridge (включая bridge.env с токеном) остаются — удалите вручную, если нужно.
# Правило брандмауэра удаляется отдельно, от администратора:
#   Remove-NetFirewallRule -DisplayName 'Botty Bridge (LAN, Pi only)'
$name = 'Botty Bridge'
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*botty_bridge.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Write-Host 'Задача удалена, процесс моста остановлен.'
