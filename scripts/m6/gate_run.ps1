# Gate do M6 (spec §13, ADR 0008 §10): curso com várias aulas, >= 3 h, de ponta a ponta,
# offline, sobrevivendo a kills no ASR, no TTS e no commit sem refazer trabalho concluído.
# Rode no SEU terminal (job longo de GPU; CLAUDE.md):
#
#   powershell -ExecutionPolicy Bypass -File scripts/m6/gate_run.ps1 `
#       -CourseDir "D:\cursos\pintura" -Source en -Voice "minha-voz"
#
# Passos: (1) confere que a rede está desligada; (2) importa o curso e cria um job por aula;
# (3) mata o worker durante o ASR e durante o TTS; (4) derruba o worker logo depois de promover
# o artefato do próximo commit (BABELITH_FAULT_CRASH_AT); (5) termina o curso; (6) amostra VRAM/RAM
# a cada 5 s; (7) gera o relatório (python -m babelith.bench.m6_gate). O log tem só ids e
# contagens, nunca texto de aula.
param(
    [Parameter(Mandatory = $true)][string]$CourseDir,
    [string]$Source = "en",
    [string]$Target = "pt-BR",
    [string]$Mode = "full",
    [string]$Voice = "",
    [string]$ProfileName = "balanced",
    [string]$Workspace = "",
    [double]$MinHours = 3.0,
    [int]$KillDelaySeconds = 20,
    [switch]$SkipNetworkCheck
)
$ErrorActionPreference = "Continue"  # native stderr must not abort (PS 5.1); exit codes are checked
$env:PYTHONIOENCODING = "utf-8"
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repo
if (-not $Workspace) {
    $Workspace = if ($env:BABELITH_WORKSPACE) { $env:BABELITH_WORKSPACE } else { Join-Path $env:LOCALAPPDATA "BABELITH" }
}
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$logs = Join-Path $Workspace "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$log = Join-Path $logs "m6-gate-$stamp.log"
$peaks = Join-Path $logs "m6-gate-$stamp-peaks.csv"
Start-Transcript -Path $log | Out-Null

function Invoke-Babelith([string[]]$CliArgs) {
    $out = & uv run --frozen babelith --workspace $Workspace @CliArgs
    if ($LASTEXITCODE -ne 0) { throw "babelith $($CliArgs[0]) $($CliArgs[1]) saiu com $LASTEXITCODE" }
    return ($out -join "`n")
}
function Test-Online { return [bool](Test-NetConnection 1.1.1.1 -Port 443 -InformationLevel Quiet -WarningAction SilentlyContinue) }
function Start-Worker {
    return Start-Process -FilePath "uv" -ArgumentList @("run", "--frozen", "babelith", "--workspace", "`"$Workspace`"", "worker", "run") -PassThru -NoNewWindow
}
function Stop-Worker($proc) {
    & taskkill /T /F /PID $proc.Id | Out-Null  # the whole tree: uv, worker, runtime
    Start-Sleep -Seconds 3
}
function Wait-Stage([string[]]$WaitArgs) {
    & uv run --frozen python scripts/m6/wait_for.py --workspace $Workspace @WaitArgs | Out-Host
    return ($LASTEXITCODE -eq 0)
}

# 1) offline
$offline = "unknown"
if (-not $SkipNetworkCheck) {
    if (Test-Online) {
        Read-Host "A rede está ligada. Desligue o Wi-Fi/cabo (ou bloqueie no firewall) e pressione Enter"
    }
    $offline = if (Test-Online) { "no" } else { "yes" }
    Write-Host "rede indisponível: $offline"
}

# 6) VRAM/RAM sampler (background job)
$sampler = Start-Job -ArgumentList $peaks -ScriptBlock {
    param($csv)
    "ts,vram_mb,ram_mb" | Out-File -FilePath $csv -Encoding utf8
    while ($true) {
        $vram = ""
        try { $vram = (& nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | Select-Object -First 1).Trim() } catch {}
        $ram = (Get-Process python -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum / 1MB
        "{0},{1},{2:F0}" -f (Get-Date -Format o), $vram, $ram | Out-File -FilePath $csv -Append -Encoding utf8
        Start-Sleep -Seconds 5
    }
}

# 2) import and one job per lesson
$t0 = Get-Date
$imp = Invoke-Babelith @("import", $CourseDir, "--json") | ConvertFrom-Json
$courseId = $imp.course_id
if (-not $courseId) { throw "a importação não criou um curso (passe uma pasta)" }
$create = @("jobs", "create", "--course", $courseId, "--source", $Source, "--target", $Target,
    "--mode", $Mode, "--profile", $ProfileName, "--json")
if ($Voice) { $create += @("--voice", $Voice) }
$created = Invoke-Babelith $create | ConvertFrom-Json
Write-Host "curso: $courseId  aulas: $($created.items.Count)"

# 3) kill during ASR, then during TTS
$w = Start-Worker
if (Wait-Stage @("--stage", "asr,detect_language", "--running")) { Start-Sleep -Seconds $KillDelaySeconds; Stop-Worker $w; Write-Host "kill no ASR" } else { Stop-Worker $w }
if ($Mode -ne "subtitles") {
    $w = Start-Worker
    if (Wait-Stage @("--stage", "tts", "--succeeded", "2", "--running")) { Start-Sleep -Seconds ([Math]::Max(1, [int]($KillDelaySeconds / 2))); Stop-Worker $w; Write-Host "kill no TTS" } else { Stop-Worker $w }
}

# 4) crash right after promoting the next artifact, before its commit
$crashes = 0
$env:BABELITH_FAULT_CRASH_AT = "commit.after_promote"  # the next commit, whatever its stage
& uv run --frozen babelith --workspace $Workspace worker run --until-idle | Out-Host
if ($LASTEXITCODE -eq 86) { $crashes += 1; Write-Host "crash no commit (86)" }
Remove-Item Env:\BABELITH_FAULT_CRASH_AT

# 5) finish the course
Invoke-Babelith @("worker", "run", "--until-idle") | Out-Host
Write-Host ("tempo total: {0:N1} min" -f ((Get-Date) - $t0).TotalMinutes)
Stop-Job $sampler | Out-Null; Remove-Job $sampler | Out-Null
& uv run --frozen babelith --workspace $Workspace courses status $courseId | Out-Host

# 7) report
& uv run --frozen python -m babelith.bench.m6_gate --course $courseId --workspace $Workspace `
    --offline $offline --crash-exits $crashes --peaks $peaks `
    --min-hours ([string]::Format([System.Globalization.CultureInfo]::InvariantCulture, "{0:F2}", $MinHours))
$code = $LASTEXITCODE
Stop-Transcript | Out-Null
exit $code
