# Gate do M5 (spec §13): MKV dublado PT-BR verificado de aulas reais em EN e ZH.
# Rode no SEU terminal (job longo de GPU; CLAUDE.md):
#
#   powershell -ExecutionPolicy Bypass -File scripts/m5/gate_run.ps1 `
#       -Media "C:\DEV\BABELITH\vids\aula_en.mp4" -Media2 "C:\DEV\BABELITH\vids\aula_zh.mp4" `
#       -Voice "minha-voz"
#
# Para cada amostra: importa, cria o job (modo full, perfil balanced, destino pt-BR), roda o
# worker, exporta (MKV + legendas + manifesto) e gera o relatório (scripts/m5/gate_report.py).
# Bloqueios abertos impedem o export: o script lista os códigos e segue para a próxima amostra;
# revise com `babelith jobs issues` e aceite com `babelith jobs accept`, depois rode o export e o
# relatório de novo. O log tem só ids e contagens, nunca texto de aula.
param(
    [Parameter(Mandatory = $true)][string]$Media,
    [string]$Media2 = "",
    [string]$Source = "en",
    [string]$Source2 = "zh-CN",
    [string]$Voice = "",
    [string]$ProfileName = "balanced",
    [string]$Workspace = ""
)
$ErrorActionPreference = "Continue"  # native stderr must not abort (PS 5.1); exit codes are checked
$env:PYTHONIOENCODING = "utf-8"  # reports print non-ASCII (→, accents) through redirected stdout
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repo
if (-not $Workspace) {
    $Workspace = if ($env:BABELITH_WORKSPACE) { $env:BABELITH_WORKSPACE } else { Join-Path $env:LOCALAPPDATA "BABELITH" }
}
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$logs = Join-Path $Workspace "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$log = Join-Path $logs "m5-gate-$stamp.log"
Start-Transcript -Path $log | Out-Null

function Invoke-Babelith([string[]]$CliArgs) {
    $out = & uv run --frozen babelith --workspace $Workspace @CliArgs
    if ($LASTEXITCODE -ne 0) { throw "babelith $($CliArgs[0]) $($CliArgs[1]) saiu com $LASTEXITCODE" }
    return ($out -join "`n")
}

$samples = @(@{ Media = $Media; Source = $Source })
if ($Media2) { $samples += @{ Media = $Media2; Source = $Source2 } }
$codes = @()
foreach ($sample in $samples) {
    $t0 = Get-Date
    Write-Host "== amostra: $($sample.Media)  origem: $($sample.Source)  perfil: $ProfileName"
    $imp = Invoke-Babelith @("import", $sample.Media, "--json") | ConvertFrom-Json
    $mediaId = $imp.items[0].media_id
    if (-not $mediaId) { throw "importacao falhou: $($imp.items[0].message)" }
    $create = @("jobs", "create", "--media", $mediaId, "--source", $sample.Source, "--target", "pt-BR",
        "--mode", "full", "--profile", $ProfileName, "--json")
    if ($Voice) { $create += @("--voice", $Voice) }
    $jobId = (Invoke-Babelith $create | ConvertFrom-Json).id
    Write-Host "job: $jobId"
    Invoke-Babelith @("worker", "run", "--until-idle") | Out-Host
    Write-Host ("tempo da amostra: {0:N1} min" -f ((Get-Date) - $t0).TotalMinutes)
    $iss = Invoke-Babelith @("jobs", "issues", $jobId, "--json") | ConvertFrom-Json
    $iss | Group-Object code | ForEach-Object { Write-Host "issues $($_.Name): $($_.Count)" }  # counts only: no lesson text in the log

    $exports = Join-Path $logs "m5-gate-$jobId-exports.json"
    $te = Get-Date
    $exp = & uv run --frozen babelith --workspace $Workspace export $jobId --json
    $expCode = $LASTEXITCODE
    $exportSeconds = ((Get-Date) - $te).TotalSeconds
    if ($expCode -ne 0) {
        Write-Host "export recusado (saida $expCode): revise os bloqueios com 'babelith jobs issues $jobId'"
        $codes += $expCode
        continue
    }
    [System.IO.File]::WriteAllText($exports, ($exp -join "`n"), (New-Object System.Text.UTF8Encoding($false)))
    & uv run --frozen python scripts/m5/gate_report.py $jobId --exports $exports `
        --export-seconds ([string]::Format([System.Globalization.CultureInfo]::InvariantCulture, "{0:F1}", $exportSeconds)) `
        --workspace $Workspace
    $codes += $LASTEXITCODE
}
Stop-Transcript | Out-Null
if ($codes | Where-Object { $_ -ne 0 }) { exit 1 }
exit 0
