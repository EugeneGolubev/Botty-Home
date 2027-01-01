# Botty Home S21: один раз на новом ПК, от администратора, под учётной записью, где будет работать агент:
#   powershell -ExecutionPolicy Bypass -File enable-ssh.ps1 -PublicKey "<строка из id_ed25519.pub>" -From "<IP управляющего ПК>"
# Включает сервер OpenSSH (встроенный в Windows): вход только по этому ключу (без пароля) и только с адреса -From.
# Если Windows не может докачать компонент (0x800f0954, "source files could not be found") — временно отключает
# политику WSUS и повторяет, а при неудаче ставит официальную сборку Microsoft Win32-OpenSSH с GitHub.
# Откат: Stop-Service sshd; Remove-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
#        (ручная сборка: sc.exe delete sshd; удалить "C:\Program Files\OpenSSH")
param([Parameter(Mandatory = $true)][string]$PublicKey, [Parameter(Mandatory = $true)][string]$From)
$ErrorActionPreference = 'Stop'
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Запустите PowerShell от имени администратора.' }
if ($PublicKey -notmatch '^ssh-ed25519 [A-Za-z0-9+/=]+( .*)?$') { throw 'Нужен открытый ключ вида: ssh-ed25519 AAAA...' }
[void][Net.IPAddress]::Parse($From)

function Install-FromGitHub {
    # Официальная сборка Microsoft: https://github.com/PowerShell/Win32-OpenSSH (ставится, когда компонент Windows недоступен)
    Write-Host 'Компонент Windows недоступен — ставлю официальную сборку OpenSSH с GitHub...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $zip = Join-Path $env:TEMP 'OpenSSH-Win64.zip'
    $dst = Join-Path $env:ProgramFiles 'OpenSSH'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/PowerShell/Win32-OpenSSH/releases/latest/download/OpenSSH-Win64.zip' -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $env:ProgramFiles -Force
    if (-not (Test-Path $dst)) { Move-Item (Join-Path $env:ProgramFiles 'OpenSSH-Win64') $dst -Force }
    Remove-Item $zip -ErrorAction SilentlyContinue
    & (Join-Path $dst 'install-sshd.ps1')
}

function Ensure-Server {
    if (Get-Service sshd -ErrorAction SilentlyContinue) { return }
    $cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server*' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cap) {
        try { Add-WindowsCapability -Online -Name $cap.Name | Out-Null; if (Get-Service sshd -ErrorAction SilentlyContinue) { return } }
        catch { Write-Host "Windows не смогла установить компонент: $($_.Exception.Message)" }
        # частая причина 0x800f0954 — политика WSUS: временно разрешаем обычный Windows Update и повторяем
        $au = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
        $old = (Get-ItemProperty -Path $au -Name UseWUServer -ErrorAction SilentlyContinue).UseWUServer
        if ($old -eq 1) {
            try {
                Set-ItemProperty -Path $au -Name UseWUServer -Value 0
                Restart-Service wuauserv -ErrorAction SilentlyContinue
                Add-WindowsCapability -Online -Name $cap.Name | Out-Null
            } catch { Write-Host "Повтор через Windows Update не удался: $($_.Exception.Message)" }
            finally { Set-ItemProperty -Path $au -Name UseWUServer -Value 1; Restart-Service wuauserv -ErrorAction SilentlyContinue }
        }
        if (Get-Service sshd -ErrorAction SilentlyContinue) { return }
    }
    Install-FromGitHub
    if (-not (Get-Service sshd -ErrorAction SilentlyContinue)) { throw 'Не удалось установить сервер OpenSSH ни компонентом Windows, ни с GitHub. Проверьте интернет на этом ПК.' }
}

Ensure-Server
# правило брандмауэра сужаем до адреса -From
$rule = Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue
if ($rule) { $rule | Set-NetFirewallRule -Enabled True -Profile Any -RemoteAddress $From }
else { New-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -DisplayName 'OpenSSH Server (sshd)' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -RemoteAddress $From | Out-Null }
$dir = Join-Path $env:ProgramData 'ssh'
Set-Service sshd -StartupType Automatic
Start-Service sshd          # первый запуск создаёт sshd_config и ключи узла
Stop-Service sshd
$conf = Join-Path $dir 'sshd_config'
$text = Get-Content $conf | Where-Object { $_ -notmatch '^\s*#?\s*PasswordAuthentication\b' }
Set-Content -Path $conf -Value (@('PasswordAuthentication no') + $text) -Encoding Ascii
$keys = Join-Path $dir 'administrators_authorized_keys'
if (-not ((Test-Path $keys) -and (Select-String -Path $keys -SimpleMatch $PublicKey -Quiet))) { Add-Content -Path $keys -Value $PublicKey -Encoding Ascii }
icacls $keys /inheritance:r /grant '*S-1-5-32-544:F' '*S-1-5-18:F' | Out-Null
Restart-Service sshd
$ip = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway }).IPv4Address.IPAddress
Write-Host "Готово. Пользователь: $($id.Name); адрес: $($ip -join ', ')"
