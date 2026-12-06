# Botty Home: какая модель отвечает как «ПК» (S05). HA и диспетчер обращаются к имени botty-pc,
# поэтому модель меняется здесь, без правок в HA и на Pi.
#   powershell -ExecutionPolicy Bypass -File pc\ollama\set-pc-model.ps1 -Model gemma-4-12b-lms
#   powershell -ExecutionPolicy Bypass -File pc\ollama\set-pc-model.ps1          # показать список и текущую
# Новая модель из LM Studio подключается без копии файла: pc\ollama\import-gguf.ps1
param([string]$Model, [string]$Alias = 'botty-pc')
$ErrorActionPreference = 'Continue'
$api = 'http://127.0.0.1:11434'
$models = (Invoke-RestMethod "$api/api/tags" -TimeoutSec 5).models
$aliasDigest = ($models | Where-Object { $_.name -eq "${Alias}:latest" }).digest
if (-not $Model) {
    Write-Host 'Модели в Ollama:'
    $models | Where-Object { $_.name -ne "${Alias}:latest" } | ForEach-Object {
        $mark = if ($_.digest -eq $aliasDigest) { '  <- сейчас botty-pc' } else { '' }
        Write-Host ("  {0}  ({1:N1} ГБ){2}" -f ($_.name -replace ':latest$', ''), ($_.size / 1GB), $mark)
    }
    exit 0
}
$src = $Model -replace ':latest$', ''
if (-not ($models | Where-Object { $_.name -eq "${src}:latest" })) { throw "Нет модели $src в Ollama (см. список без -Model)" }
Invoke-RestMethod -Method Post "$api/api/copy" -ContentType 'application/json' `
    -Body (@{ source = $src; destination = $Alias } | ConvertTo-Json) | Out-Null
# выгрузить старую модель, чтобы следующий запрос загрузил новую
Invoke-RestMethod -Method Post "$api/api/generate" -ContentType 'application/json' `
    -Body (@{ model = $Alias; keep_alive = 0 } | ConvertTo-Json) -TimeoutSec 30 | Out-Null
Write-Host "$Alias -> $src. Новые запросы HA и диспетчера пойдут в эту модель (место на диске не тратится)."
