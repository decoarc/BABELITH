# Gate do M4 (spec §13): prévia da dublagem PT-BR de aulas reais em EN e ZH.
# Rode no SEU terminal (job longo de GPU; CLAUDE.md):
#
#   powershell -ExecutionPolicy Bypass -File scripts/m4/gate_run.ps1 `
#       -Media "C:\DEV\BABELITH\vids\aula_en.mp4" -Media2 "C:\DEV\BABELITH\vids\aula_zh.mp4" `
#       -Voice "minha-voz"
#
# Para cada amostra: importa, cria o job (modo audio, perfil balanced, destino pt-BR), roda o
# worker, exporta legendas + prévia, edita uma fala e roda o worker de novo (o relatório
# confere que só 1 take foi sintetizado), gera o relatório (scripts/m4/gate_report.py) e a
# planilha de revisão (scripts/m4/review_sheet.py). O log tem só contagens, nunca texto de aula.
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
$log = Join-Path $logs "m4-gate-$stamp.log"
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
        "--mode", "audio", "--profile", $ProfileName, "--json")
    if ($Voice) { $create += @("--voice", $Voice) }
    $jobId = (Invoke-Babelith $create | ConvertFrom-Json).id
    Write-Host "job: $jobId"
    Invoke-Babelith @("worker", "run", "--until-idle") | Out-Host
    Write-Host ("tempo da amostra: {0:N1} min" -f ((Get-Date) - $t0).TotalMinutes)
    $exports = Join-Path $logs "m4-gate-$jobId-exports.json"
    $exp = Invoke-Babelith @("export", $jobId, "--json")
    [System.IO.File]::WriteAllText($exports, $exp, (New-Object System.Text.UTF8Encoding($false)))

    # edita uma fala com take ok e roda de novo: só ela deve ser sintetizada
    $units = (Invoke-Babelith @("dub", "show", $jobId, "--json") | ConvertFrom-Json).units
    $unit = $units | Where-Object { $_.take -eq "ok" } | Select-Object -Skip 1 -First 1
    $edited = ""
    if ($unit) {
        $edited = $unit.id
        Invoke-Babelith @("dub", "edit", $jobId, $edited, "--text", "$($unit.dub_text) Certo.") | Out-Null
        Write-Host "fala editada: $edited"
        Invoke-Babelith @("worker", "run", "--until-idle") | Out-Host
    }
    $reportArgs = @("scripts/m4/gate_report.py", $jobId, "--exports", $exports, "--workspace", $Workspace)
    if ($edited) { $reportArgs += @("--edited-unit", $edited) }
    & uv run --frozen python @reportArgs
    $codes += $LASTEXITCODE
    & uv run --frozen python scripts/m4/review_sheet.py $jobId --workspace $Workspace
    $iss = Invoke-Babelith @("jobs", "issues", $jobId, "--json") | ConvertFrom-Json
    $iss | Group-Object code | ForEach-Object { Write-Host "issues $($_.Name): $($_.Count)" }  # counts only: no lesson text in the log
}
Stop-Transcript | Out-Null
if ($codes | Where-Object { $_ -ne 0 }) { exit 1 }
exit 0
