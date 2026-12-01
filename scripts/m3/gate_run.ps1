# Gate do M3 (spec §13): legendas PT-BR de aulas reais em EN e ZH.
# Rode no SEU terminal (job longo de GPU; CLAUDE.md):
#
#   powershell -ExecutionPolicy Bypass -File scripts/m3/gate_run.ps1 `
#       -Media "C:\DEV\BABELITH\vids\aula_en.mp4" -Media2 "C:\DEV\BABELITH\vids\aula_zh.mp4"
#
# Para cada amostra: importa, cria o job (perfil balanced, destino pt-BR), roda o worker,
# cria um 2o job com outro destino (confere o reaproveitamento do ASR), exporta as legendas,
# gera o relatorio (scripts/m3/gate_report.py) e a planilha de revisao humana
# (scripts/m3/review_sheet.py). Log em <workspace>\logs\m3-gate-<data>.log.
param(
    [Parameter(Mandatory = $true)][string]$Media,
    [string]$Media2 = "",
    [string]$Source = "en",
    [string]$Source2 = "zh-CN",
    [string]$ProfileName = "balanced",
    [string]$Workspace = ""
)
$ErrorActionPreference = "Continue"  # native stderr must not abort (PS 5.1); exit codes are checked
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repo
if (-not $Workspace) {
    $Workspace = if ($env:BABELITH_WORKSPACE) { $env:BABELITH_WORKSPACE } else { Join-Path $env:LOCALAPPDATA "BABELITH" }
}
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$logs = Join-Path $Workspace "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$log = Join-Path $logs "m3-gate-$stamp.log"
Start-Transcript -Path $log | Out-Null

function Invoke-Babelith([string[]]$CliArgs) {
    $out = & uv run --frozen babelith --workspace $Workspace @CliArgs
    if ($LASTEXITCODE -ne 0) { throw "babelith $($CliArgs -join ' ') saiu com $LASTEXITCODE" }
    return ($out -join "`n")
}

function New-Job([string]$MediaId, [string]$Src, [string]$Target) {
    $job = Invoke-Babelith @("jobs", "create", "--media", $MediaId, "--source", $Src, "--target", $Target,
        "--mode", "subtitles", "--profile", $ProfileName, "--json") | ConvertFrom-Json
    return $job.id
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
    $jobId = New-Job $mediaId $sample.Source "pt-BR"
    Write-Host "job pt-BR: $jobId"
    Invoke-Babelith @("worker", "run", "--until-idle") | Out-Host
    $other = if ($sample.Source -like "zh*") { "en" } else { "zh-CN" }
    $job2 = New-Job $mediaId $sample.Source $other
    Write-Host "job $other (reuso do ASR): $job2"
    Invoke-Babelith @("worker", "run", "--until-idle") | Out-Host
    Write-Host ("tempo da amostra: {0:N1} min" -f ((Get-Date) - $t0).TotalMinutes)
    $exports = Join-Path $logs "m3-gate-$jobId-exports.json"
    $exp = Invoke-Babelith @("export", $jobId, "--format", "all", "--json")
    [System.IO.File]::WriteAllText($exports, $exp, (New-Object System.Text.UTF8Encoding($false)))
    & uv run --frozen python scripts/m3/gate_report.py $jobId --second-job $job2 --exports $exports --workspace $Workspace
    $codes += $LASTEXITCODE
    & uv run --frozen python scripts/m3/review_sheet.py $jobId --workspace $Workspace
    $iss = Invoke-Babelith @("jobs", "issues", $jobId, "--json") | ConvertFrom-Json
    $iss | Group-Object code | ForEach-Object { Write-Host "issues $($_.Name): $($_.Count)" }  # counts only: no lesson text in the log
}
Stop-Transcript | Out-Null
if ($codes | Where-Object { $_ -ne 0 }) { exit 1 }
exit 0
