param(
    [switch]$InstallDeps,
    [string]$Version = "0.1.0"
)

$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$env:OPENBLAS_NUM_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
$Root = Split-Path -Parent $PSScriptRoot
$ReleaseDir = Join-Path $Root "releases\v$Version"
$PersonalDir = Join-Path $Root "personal"
$SpecPath = Join-Path $PSScriptRoot "VerseCopilot.spec"

Write-Host "=== VerseCopilot v$Version Dual-Target EXE Builder ===" -ForegroundColor Cyan
Write-Host "Workspace    : $Root"
Write-Host "Release Dir  : $ReleaseDir (sanitized, no personal keys)"
Write-Host "Personal Dir : $PersonalDir (keeps your own config/cache)"

if ($InstallDeps) {
    Write-Host "[1/3] Installing UI & packaging dependencies via py -3..." -ForegroundColor Yellow
    py -3 -m pip install --upgrade pywebview pyinstaller
}

# Verify pyinstaller & pywebview are available
py -3 -c "import webview, PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Missing pywebview or PyInstaller. Installing now..." -ForegroundColor Yellow
    py -3 -m pip install pywebview pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "Failed to install pywebview / pyinstaller." }
}

New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
New-Item -ItemType Directory -Force -Path $PersonalDir | Out-Null

Push-Location $Root
try {
    Write-Host "[2/4] Running PyInstaller (console=False, onefile)..." -ForegroundColor Cyan
    py -3 -m PyInstaller --noconfirm --clean --distpath "$ReleaseDir" --workpath "$Root\build\_work" "$SpecPath"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

    Write-Host "[3/4] Generating sanitized public release in $ReleaseDir..." -ForegroundColor Cyan
    $SrcCfg = Join-Path $Root "config.json"
    $OutCfg = Join-Path $ReleaseDir "config.json"
    if (Test-Path $SrcCfg) {
        $cfg = Get-Content $SrcCfg -Raw -Encoding UTF8 | ConvertFrom-Json
        # Never leak personal credentials or local mic selections into public release
        $cfg.passphrase = ""
        $cfg.deepseek_api_key = ""
        if ($cfg.controls -and ($cfg.controls.PSObject.Properties.Name -contains "mic_device")) {
            $cfg.controls.mic_device = $null
        }
        $jsonText = $cfg | ConvertTo-Json -Depth 10
        [System.IO.File]::WriteAllText($OutCfg, $jsonText, (New-Object System.Text.UTF8Encoding($false)))
    }
    $ChangelogSrc = Join-Path $Root "CHANGELOG.md"
    if (Test-Path $ChangelogSrc) {
        Copy-Item -Force $ChangelogSrc (Join-Path $ReleaseDir "CHANGELOG.md")
    }
    $UsageSrc = Join-Path $Root "USAGE.md"
    if (Test-Path $UsageSrc) {
        Copy-Item -Force $UsageSrc (Join-Path $ReleaseDir "USAGE.md")
    }
    $GuideSrc = Join-Path $PSScriptRoot "README_RELEASE.txt"
    if (Test-Path $GuideSrc) {
        Copy-Item -Force $GuideSrc (Join-Path $ReleaseDir "README_FIRST.txt")
    }

    $ZipPath = Join-Path $Root "releases\VerseCopilot-v$Version-win64.zip"
    if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
    Compress-Archive -Path "$ReleaseDir\*" -DestinationPath $ZipPath -CompressionLevel Optimal

    Write-Host "[4/4] Syncing personal edition in $PersonalDir..." -ForegroundColor Cyan
    Copy-Item -Force (Join-Path $ReleaseDir "VerseCopilot.exe") (Join-Path $PersonalDir "VerseCopilot.exe")
    if (Test-Path $ChangelogSrc) {
        Copy-Item -Force $ChangelogSrc (Join-Path $PersonalDir "CHANGELOG.md")
    }
    $PersonalCfg = Join-Path $PersonalDir "config.json"
    if (-not (Test-Path $PersonalCfg) -and (Test-Path $SrcCfg)) {
        Copy-Item -Force $SrcCfg $PersonalCfg
    }
    foreach ($sub in @("models", "tts_cache")) {
        $srcSub = Join-Path $Root $sub
        $dstSub = Join-Path $PersonalDir $sub
        if ((Test-Path $srcSub) -and (-not (Test-Path $dstSub))) {
            Copy-Item -Recurse -Force $srcSub $dstSub
        }
    }

    Write-Host ""
    Write-Host "Build succeeded!" -ForegroundColor Green
    Write-Host "Public Release (Sanitized) : $ReleaseDir\VerseCopilot.exe"
    Write-Host "Baidu / GitHub Release ZIP : $ZipPath"
    Write-Host "Personal Edition (Synced)  : $PersonalDir\VerseCopilot.exe"
} finally {
    Pop-Location
}
