# Botty Home S21: один раз на новом ПК, от администратора, под учётной записью, где будет работать агент:
#   powershell -ExecutionPolicy Bypass -File enable-ssh.ps1 -PublicKey "<строка из id_ed25519.pub>" -From "<IP управляющего ПК>"
# Ставит сервер OpenSSH из Windows: вход только по этому ключу (без пароля) и только с адреса -From.
# Откат: Stop-Service sshd; Remove-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
param([Parameter(Mandatory = $true)][string]$PublicKey, [Parameter(Mandatory = $true)][string]$From)
$ErrorActionPreference = 'Stop'
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Запустите PowerShell от имени администратора.' }
if ($PublicKey -notmatch '^ssh-ed25519 [A-Za-z0-9+/=]+( .*)?$') { throw 'Нужен открытый ключ вида: ssh-ed25519 AAAA...' }
[void][Net.IPAddress]::Parse($From)
$cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server*' | Select-Object -First 1
if ($cap.State -ne 'Installed') { Add-WindowsCapability -Online -Name $cap.Name | Out-Null }
# правило брандмауэра сужаем до запуска службы
$rule = Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue
if ($rule) { $rule | Set-NetFirewallRule -Enabled True -Profile Any -RemoteAddress $From }
else { New-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -DisplayName 'OpenSSH Server (sshd)' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -RemoteAddress $From | Out-Null }
$dir = Join-Path $env:ProgramData 'ssh'
$conf = Join-Path $dir 'sshd_config'
if (-not (Test-Path $conf)) { Start-Service sshd; Stop-Service sshd }   # первый запуск создаёт конфиг и ключи узла
$text = Get-Content $conf | Where-Object { $_ -notmatch '^\s*#?\s*PasswordAuthentication\b' }
Set-Content -Path $conf -Value (@('PasswordAuthentication no') + $text) -Encoding Ascii
$keys = Join-Path $dir 'administrators_authorized_keys'
if (-not ((Test-Path $keys) -and (Select-String -Path $keys -SimpleMatch $PublicKey -Quiet))) { Add-Content -Path $keys -Value $PublicKey -Encoding Ascii }
icacls $keys /inheritance:r /grant '*S-1-5-32-544:F' '*S-1-5-18:F' | Out-Null
Set-Service sshd -StartupType Automatic
Restart-Service sshd
$ip = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway }).IPv4Address.IPAddress
Write-Host "Готово. Пользователь: $($id.Name); адрес: $($ip -join ', ')"
