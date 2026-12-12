# Botty Home S12: входящий TCP 8300 (агент состояния) только с berry. Запуск от администратора:
#   powershell -ExecutionPolicy Bypass -File monitoring\windows\firewall-status.ps1 -Allow "<IP berry>,<IP berry Wi-Fi>"
# Откат: Remove-NetFirewallRule -DisplayName 'Botty Status (LAN, N01 only)'
param([Parameter(Mandatory = $true)][string]$Allow)
$ErrorActionPreference = 'Stop'
$n = 'Botty Status (LAN, N01 only)'
Get-NetFirewallRule -DisplayName $n -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $n -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8300 `
    -RemoteAddress ($Allow -split ',' | ForEach-Object { $_.Trim() }) -Profile Any | Out-Null
Get-NetFirewallRule -DisplayName $n | Get-NetFirewallAddressFilter | Format-List RemoteAddress
