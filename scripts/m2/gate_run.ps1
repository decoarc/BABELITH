# Gate do M2 (spec §13): aula >= 3 h, worker morto em dois pontos e reiniciado.
# Rode no SEU terminal (job longo de GPU; CLAUDE.md):
#
#   powershell -ExecutionPolicy Bypass -File scripts/m2/gate_run.ps1 -Media "C:\DEV\BABELITH\vids\aula.mp4" -Source zh-CN
#
# Mata a arvore do worker quando 25 % e 60 % dos chunks terminarem, reinicia, e no fim gera
# o relatorio (scripts/m2/gate_report.py). Log em <workspace>\logs\m2-gate-<data>.log.
param(
    [Parameter(Mandatory = $true)][string]$Media,
    [Parameter(Mandatory = $true)][string]$Source,
    [string]$ProfileName = "balanced",
    [string]$Workspace = "",
    [int]$PollSeconds = 15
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
$log = Join-Path $logs "m2-gate-$stamp.log"
$vram = Join-Path $logs "m2-gate-$stamp-vram.csv"
Start-Transcript -Path $log | Out-Null

function Invoke-Babelith([string[]]$CliArgs) {
    $out = & uv run --frozen babelith --workspace $Workspace @CliArgs
    if ($LASTEXITCODE -ne 0) { throw "babelith $($CliArgs -join ' ') saiu com $LASTEXITCODE" }
    return ($out -join "`n")
}

function Start-Worker([switch]$UntilIdle) {
    $wargs = @("run", "--frozen", "babelith", "--workspace", $Workspace, "worker", "run")
    if ($UntilIdle) { $wargs += "--until-idle" }
    return Start-Process -FilePath "uv" -ArgumentList $wargs -PassThru -NoNewWindow
}

function Get-Chunks([string]$JobId) {
    $st = Invoke-Babelith @("jobs", "status", $JobId, "--json") | ConvertFrom-Json
    return $st.chunks
}

function Stop-WorkerTree($Proc, [string]$Why) {
    Write-Host "[$(Get-Date -Format HH:mm:ss)] matando a arvore do worker (pid $($Proc.Id)): $Why"
    & taskkill /T /F /PID $Proc.Id | Out-Null
    Start-Sleep -Seconds 3
}

$t0 = Get-Date
Write-Host "midia: $Media  origem: $Source  perfil: $ProfileName  workspace: $Workspace"
$imp = Invoke-Babelith @("import", $Media, "--json") | ConvertFrom-Json
$mediaId = $imp.items[0].media_id
if (-not $mediaId) { throw "importacao falhou: $($imp.items[0].message)" }
$job = Invoke-Babelith @("jobs", "create", "--media", $mediaId, "--source", $Source, "--target", "pt-BR",
    "--mode", "subtitles", "--profile", $ProfileName, "--json") | ConvertFrom-Json
$jobId = $job.id
Write-Host "job: $jobId"

$sampler = $null
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $sampler = Start-Process -FilePath "nvidia-smi" -PassThru -WindowStyle Hidden -ArgumentList @(
        "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-l", "5", "-f", $vram)
}

try {
    foreach ($threshold in @(0.25, 0.60)) {
        $w = Start-Worker
        while ($true) {
            Start-Sleep -Seconds $PollSeconds
            $c = Get-Chunks $jobId
            Write-Host "[$(Get-Date -Format HH:mm:ss)] chunks $($c.succeeded)/$($c.total) (rodando $($c.running))"
            if ($w.HasExited) { throw "o worker saiu sozinho antes do kill (codigo $($w.ExitCode))" }
            if ($c.total -gt 0 -and ($c.succeeded / $c.total) -ge $threshold) { break }
        }
        Stop-WorkerTree $w ("{0:P0} dos chunks concluidos" -f $threshold)
    }
    $w = Start-Worker -UntilIdle
    $w.WaitForExit()
    Write-Host "worker final saiu com $($w.ExitCode)"
}
finally {
    if ($sampler -and -not $sampler.HasExited) { Stop-Process -Id $sampler.Id -Force }
}

Write-Host ("tempo total: {0:N1} min" -f ((Get-Date) - $t0).TotalMinutes)
& uv run --frozen python scripts/m2/gate_report.py $jobId --workspace $Workspace --vram-log $vram
$code = $LASTEXITCODE
Stop-Transcript | Out-Null
exit $code
