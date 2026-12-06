# Botty Home: подключить GGUF из LM Studio к Ollama без копии файла (S05).
# Жесткая ссылка в хранилище Ollama (тот же диск) + ollama create; Ollama видит готовый слой и не копирует.
#   powershell -ExecutionPolicy Bypass -File pc\ollama\import-gguf.ps1 -Gguf "D:\LLMSTUDIO_Models\...\model.gguf" -Name my-model-lms
# Требования: OLLAMA_MODELS на том же томе NTFS, что и GGUF; Ollama запущена. Файлы mmproj (зрение) не подключаются.
param(
    [Parameter(Mandatory = $true)][string]$Gguf,
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$ModelsDir = 'D:\Ollama\models'
)
$ErrorActionPreference = 'Stop'
$exe = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
$Gguf = (Resolve-Path $Gguf).Path
if ([IO.Path]::GetPathRoot($Gguf) -ne [IO.Path]::GetPathRoot($ModelsDir)) { throw 'GGUF и хранилище Ollama на разных дисках: жесткая ссылка невозможна.' }
$free0 = (Get-PSDrive ([IO.Path]::GetPathRoot($ModelsDir).Substring(0, 1))).Free
$hash = (Get-FileHash $Gguf -Algorithm SHA256).Hash.ToLower()
$blobs = Join-Path $ModelsDir 'blobs'
New-Item -ItemType Directory -Force $blobs | Out-Null
$blob = Join-Path $blobs "sha256-$hash"
if (-not (Test-Path $blob)) { New-Item -ItemType HardLink -Path $blob -Target $Gguf | Out-Null }
$mf = New-TemporaryFile
Set-Content $mf "FROM $Gguf" -Encoding ascii
& $exe create $Name -f $mf.FullName
Remove-Item $mf
$used = [int](($free0 - (Get-PSDrive ([IO.Path]::GetPathRoot($ModelsDir).Substring(0, 1))).Free) / 1MB)
Write-Host "Готово: $Name. Дополнительно занято на диске: $used МБ."
