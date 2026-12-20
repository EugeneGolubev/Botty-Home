# Botty Home S17: выгрузить Ollama (модели, задачу «Botty Ollama», процессы). Botty Status не трогает.
$ErrorActionPreference = 'Continue'
try {
  $ps = Invoke-RestMethod -TimeoutSec 5 http://127.0.0.1:11434/api/ps
  foreach ($m in $ps.models) { & ollama stop $m.name 2>$null }
} catch {}
Stop-ScheduledTask -TaskName 'Botty Ollama' -ErrorAction SilentlyContinue
Get-Process -Name 'ollama', 'ollama app', 'llama-server' -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
  Where-Object { $_.CommandLine -like '*start_ollama.pyw*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Output 'Ollama выгружена'
