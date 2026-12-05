# Botty Home: правило брандмауэра для моста (S06). Запускать от администратора:
#   powershell -ExecutionPolicy Bypass -File bridge\firewall-rule.ps1 -Allow "<IP Pi с HA>,<IP Pi с диспетчером>"
# Разрешает только входящий TCP на порт моста, только с перечисленных адресов, только в частной сети.
param(
    [Parameter(Mandatory = $true)][string]$Allow,
    [int]$Port = 8200
)
$ErrorActionPreference = 'Stop'
$name = 'Botty Bridge (LAN, Pi only)'
Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port `
    -RemoteAddress ($Allow -split '\s*,\s*') -Profile Private `
    -Description 'Botty Home S06: мост подписок, только Raspberry Pi из домашней сети.' | Out-Null
Get-NetFirewallRule -DisplayName $name | Get-NetFirewallAddressFilter | Select-Object RemoteAddress
