# MindMath Studio · 构建脚本（PowerShell）
#
# 用法：
#   .\packaging\build.ps1                # 构建 one-folder 产物
#   .\packaging\build.ps1 -Clean         # 先清理 build/dist
#   .\packaging\build.ps1 -SkipFrontend  # 跳过前端构建（已构建过时）
#   .\packaging\build.ps1 -Installer     # 额外生成 NSIS 安装包（需已安装 makensis）

[CmdletBinding()]
param(
    [switch]$Clean,
    [switch]$SkipFrontend,
    [switch]$Installer
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path $python)) {
    throw "未找到虚拟环境：$python。请先执行 python -m venv .venv 并安装依赖。"
}

# ── 1. 前端构建 ─────────────────────────────────────────────
if (-not $SkipFrontend) {
    Write-Host '[1/4] 构建前端 ...' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'web')
    try {
        npm ci --no-fund --no-audit
        if ($LASTEXITCODE -ne 0) { throw 'npm ci 失败' }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'vite build 失败' }
    }
    finally {
        Pop-Location
    }
}

$distIndex = Join-Path $root 'src\mindmath\web_dist\index.html'
if (-not (Test-Path $distIndex)) {
    throw "前端产物缺失：$distIndex"
}

# ── 2. 清理 ─────────────────────────────────────────────────
if ($Clean) {
    Write-Host '[2/4] 清理 build/ 与 dist/ ...' -ForegroundColor Cyan
    foreach ($dir in @('build', 'dist')) {
        $path = Join-Path $root $dir
        if (Test-Path $path) { Remove-Item -Recurse -Force $path }
    }
}
else {
    Write-Host '[2/4] 跳过清理（使用 -Clean 可强制清理）' -ForegroundColor DarkGray
}

# ── 3. PyInstaller ──────────────────────────────────────────
Write-Host '[3/4] 运行 PyInstaller ...' -ForegroundColor Cyan
Push-Location $root
try {
    & $python -m PyInstaller 'packaging\mindmath.spec' --noconfirm --distpath dist --workpath build
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 失败' }
}
finally {
    Pop-Location
}

# ── 4. 自检（打包验收，方案 §10.3.2）────────────────────────
Write-Host '[4/4] 打包产物自检 ...' -ForegroundColor Cyan
$exe = Join-Path $root 'dist\MindMathStudio\MindMathStudio.exe'
if (-not (Test-Path $exe)) { throw "未找到可执行文件：$exe" }

& $exe --selftest --strict
if ($LASTEXITCODE -ne 0) { throw "自检失败（exit $LASTEXITCODE）" }

$sizeMB = [math]::Round(
    (Get-ChildItem (Join-Path $root 'dist\MindMathStudio') -Recurse -File |
        Measure-Object Length -Sum).Sum / 1MB, 1)
Write-Host "构建完成：dist\MindMathStudio  ($sizeMB MB)" -ForegroundColor Green

# ── 5. 安装器（可选）───────────────────────────────────────
if ($Installer) {
    $makensis = Get-Command makensis -ErrorAction SilentlyContinue
    if (-not $makensis) {
        Write-Warning '未找到 makensis（NSIS），跳过安装包构建。'
        exit 0
    }
    Write-Host '构建 NSIS 安装包 ...' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'packaging')
    try {
        & $makensis.Source 'installer.nsi'
        if ($LASTEXITCODE -ne 0) { throw 'NSIS 失败' }
    }
    finally {
        Pop-Location
    }
}
