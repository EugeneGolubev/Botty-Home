# Botty Home: правило брандмауэра для Ollama (S05). Запускать от администратора:
#   powershell -ExecutionPolicy Bypass -File pc\ollama\firewall-ollama.ps1 -Allow "<IP Pi с HA>,<IP Pi с диспетчером>"
# Разрешает только входящий TCP 11434 для ollama.exe, только с перечисленных адресов, только в частной сети.
# У Ollama нет пароля: это правило — единственная защита API (ADR-017).
param(
    [Parameter(Mandatory = $true)][string]$Allow,
    [int]$Port = 11434,
    [string]$UserProfilePath = $env:USERPROFILE
)
$ErrorActionPreference = 'Stop'
$exe = Join-Path $UserProfilePath 'AppData\Local\Programs\Ollama\ollama.exe'
if (-not (Test-Path $exe)) { throw "Не найден $exe (укажите -UserProfilePath)" }
$name = 'Botty Ollama (LAN, Pi only)'
Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -Program $exe `
    -RemoteAddress ($Allow -split '\s*,\s*') -Profile Private `
    -Description 'Botty Home S05: Ollama, только Raspberry Pi из домашней сети.' | Out-Null
# Широкие правила, которые Windows создает по кнопке «Разрешить» для ollama.exe (любой адрес, Private+Public), —
# выключить, не удаляя (TS-006, TS-008). Вернуть: Enable-NetFirewallRule -DisplayName 'ollama.exe'
Get-NetFirewallApplicationFilter | Where-Object { $_.Program -and ($_.Program -ieq $exe) } | Get-NetFirewallRule |
    Where-Object { $_.DisplayName -ne $name -and $_.Direction -eq 'Inbound' -and $_.Action -eq 'Allow' -and $_.Enabled -eq 'True' } |
    ForEach-Object { Disable-NetFirewallRule -Name $_.Name; Write-Host "Выключено широкое правило: $($_.DisplayName) [$($_.Profile)]" }
Get-NetFirewallRule -DisplayName $name | Get-NetFirewallAddressFilter | Select-Object RemoteAddress
