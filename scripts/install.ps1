<#
.SYNOPSIS
    Installs BABELITH from a clone of the repository in one step.

.DESCRIPTION
    Checks the prerequisites (uv, FFmpeg, Node.js, pnpm), installs the Python
    core, builds the desktop UI, optionally installs the isolated engine
    runtimes and creates the desktop shortcut.

    It never downloads model weights: provision them as the runbooks in
    docs/runbooks describe.

.PARAMETER InstallMissing
    Installs missing prerequisites with winget instead of stopping.

.PARAMETER Engines
    Engine runtimes to install (each is a large download of Python packages,
    such as PyTorch): faster_whisper, hy_mt2, omnivoice, qwen3_asr, qwen3_tts,
    or all. None by default.

.PARAMETER NoShortcut
    Does not create the desktop and Start menu shortcut.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -InstallMissing -Engines faster_whisper,hy_mt2,omnivoice
#>
[CmdletBinding()]
param(
    [switch]$InstallMissing,
    [string[]]$Engines = @(),
    [switch]$NoShortcut
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$AllEngines = @('faster_whisper', 'hy_mt2', 'omnivoice', 'qwen3_asr', 'qwen3_tts')

# Exit codes follow the CLI: 2 invalid input, 3 missing dependency, 4 a step failed.
function Stop-Install([int]$Code, [string]$Message) {
    Write-Host ""
    Write-Host "ERRO: $Message" -ForegroundColor Red
    exit $Code
}

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Test-Command([string]$Name) {
    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Invoke-Checked([string]$Description, [scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) {
        Stop-Install 4 "$Description falhou (exit $LASTEXITCODE)."
    }
}

# --- Engines --------------------------------------------------------------

$selected = @()
foreach ($item in $Engines) {
    foreach ($name in ($item -split ',')) {
        $name = $name.Trim()
        if ($name -eq '') { continue }
        if ($name -eq 'all') { $selected += $AllEngines; continue }
        if ($AllEngines -notcontains $name) {
            Stop-Install 2 "engine desconhecido: '$name'. Use: $($AllEngines -join ', ') ou all."
        }
        $selected += $name
    }
}
$selected = @($selected | Select-Object -Unique)

# --- Location -------------------------------------------------------------

Write-Step "Verificando a pasta do repositório"
foreach ($synced in @('OneDrive', 'Dropbox', 'Google Drive', 'GoogleDrive', 'iCloudDrive')) {
    if ($Repo -like "*\$synced*") {
        Stop-Install 5 "o repositório está numa pasta sincronizada ($Repo). Mova-o para fora do $synced."
    }
}
Write-Host "  $Repo"

# --- Prerequisites --------------------------------------------------------

$prereqs = @(
    @{ Name = 'uv';      Commands = @('uv');               WingetId = 'astral-sh.uv' },
    @{ Name = 'FFmpeg';  Commands = @('ffmpeg', 'ffprobe'); WingetId = 'Gyan.FFmpeg' },
    @{ Name = 'Node.js'; Commands = @('node');             WingetId = 'OpenJS.NodeJS.LTS' },
    @{ Name = 'pnpm';    Commands = @('pnpm');             WingetId = 'pnpm.pnpm' }
)

Write-Step "Verificando os pré-requisitos"
$missing = @()
foreach ($p in $prereqs) {
    $absent = @($p.Commands | Where-Object { -not (Test-Command $_) })
    if ($absent.Count -eq 0) {
        Write-Host "  ok       $($p.Name)"
    } else {
        Write-Host "  faltando $($p.Name)" -ForegroundColor Yellow
        $missing += $p
    }
}

if ($missing.Count -gt 0) {
    if (-not $InstallMissing) {
        $lines = ($missing | ForEach-Object { "  winget install --exact --id $($_.WingetId)" }) -join "`n"
        Stop-Install 3 "faltam pré-requisitos. Rode de novo com -InstallMissing, ou instale-os com:`n$lines"
    }
    if (-not (Test-Command 'winget')) {
        Stop-Install 3 "o winget não está disponível. Instale os pré-requisitos manualmente (veja o README)."
    }
    foreach ($p in $missing) {
        Write-Step "Instalando $($p.Name) com winget"
        winget install --exact --id $p.WingetId --accept-source-agreements --accept-package-agreements
        if ($LASTEXITCODE -ne 0) {
            Stop-Install 3 "o winget não conseguiu instalar $($p.Name) (exit $LASTEXITCODE)."
        }
    }
    Update-SessionPath
    foreach ($p in $missing) {
        foreach ($c in $p.Commands) {
            if (-not (Test-Command $c)) {
                Stop-Install 3 "$($p.Name) foi instalado, mas '$c' não está no PATH. Abra um novo terminal e rode o script de novo."
            }
        }
    }
}

# --- Core and UI ----------------------------------------------------------

Push-Location $Repo
try {
    Write-Step "Instalando o núcleo Python (uv sync)"
    Invoke-Checked "uv sync" { uv sync --frozen }

    Write-Step "Instalando e compilando a interface (web/)"
    Invoke-Checked "pnpm install" { pnpm --dir web install --frozen-lockfile }
    Invoke-Checked "pnpm build" { pnpm --dir web build }

    foreach ($engine in $selected) {
        Write-Step "Instalando o runtime $engine (pode baixar vários GB de pacotes)"
        Invoke-Checked "uv sync do runtime $engine" { uv sync --frozen --project "runtimes/$engine" }
    }

    Write-Step "Verificando o ambiente (babelith doctor)"
    uv run --no-sync babelith doctor
    $doctorExit = $LASTEXITCODE

    if (-not $NoShortcut) {
        Write-Step "Criando o atalho BABELITH Desktop"
        Invoke-Checked "a criação do atalho" { uv run --no-sync babelith desktop --install-shortcut }
    }
} finally {
    Pop-Location
}

# --- Summary --------------------------------------------------------------

Write-Host ""
Write-Host "BABELITH instalado." -ForegroundColor Green
if ($doctorExit -ne 0) {
    Write-Host "O doctor apontou problemas (exit $doctorExit); veja a saída acima." -ForegroundColor Yellow
}
if ($selected.Count -eq 0) {
    Write-Host "Nenhum runtime de engine foi instalado. Sem eles, só o perfil 'fake' funciona."
    Write-Host "  Exemplo: scripts\install.ps1 -Engines faster_whisper,hy_mt2,omnivoice"
}
Write-Host "Os pesos dos modelos não são baixados por este script: veja docs\runbooks\."
if ($NoShortcut) {
    Write-Host "Para abrir: uv run babelith desktop"
} else {
    Write-Host "Para abrir: use o atalho BABELITH Desktop, ou rode uv run babelith desktop"
}
exit 0
