param(
    [switch]$InstallDeps,
    [string]$Version = "0.1.2"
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
    $Template = Join-Path $Root "config.example.json"
    $cfg = Get-Content -LiteralPath $Template -Raw -Encoding UTF8 | ConvertFrom-Json
    $cfg.passphrase = ""
    $cfg.deepseek_api_key = ""
    $cfg.controls.mic_device = $null
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $Stage = Join-Path $Root ("build\_work\public-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path "$Stage\docs\donate" -Force | Out-Null
    [IO.File]::WriteAllText("$Stage\config.json", ($cfg | ConvertTo-Json -Depth 20), $utf8)
    $ChangelogSrc = Join-Path $Root "CHANGELOG.md"
    $Notice = "更新公告_v$Version.md"
    $Notes = Get-Content -LiteralPath "$Root\docs\RELEASE_v$Version.md" -Raw -Encoding UTF8
    $Notes = $Notes.Replace("https://raw.githubusercontent.com/fuchunqing/VerseCopilot/v$Version/docs/donate/", "docs/donate/")
    [IO.File]::WriteAllText("$Stage\$Notice", $Notes, $utf8)
    Copy-Item -LiteralPath "$ReleaseDir\VerseCopilot.exe", $ChangelogSrc, "$Root\LICENSE" -Destination $Stage
    Copy-Item -LiteralPath "$PSScriptRoot\README_RELEASE.txt" -Destination "$Stage\README_FIRST.txt"
    Copy-Item -LiteralPath "$Root\sounds\LICENSE-AUDIO.txt" -Destination $Stage
    Copy-Item -LiteralPath "$Root\docs\donate\wechat.png", "$Root\docs\donate\alipay.png" -Destination "$Stage\docs\donate"
    $ZipPath = Join-Path $Root "releases\VerseCopilot-v$Version-win64.zip"
    $TempZip = "$Stage.zip"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($Stage, $TempZip, [IO.Compression.CompressionLevel]::Optimal, $false, [Text.Encoding]::UTF8)
    Get-ChildItem -LiteralPath $Stage -Force | Where-Object Name -ne "VerseCopilot.exe" | Copy-Item -Destination $ReleaseDir -Recurse -Force
    Copy-Item -LiteralPath $TempZip -Destination $ZipPath -Force
    Remove-Item -LiteralPath $TempZip -Force
    if ((Split-Path $Stage -Parent) -eq "$Root\build\_work" -and (Split-Path $Stage -Leaf) -match '^public-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $Stage -Recurse -Force
    }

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
