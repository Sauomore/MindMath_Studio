# MindMath Studio · 开发脚本（PowerShell）
#
# 用法：
#   .\scripts\dev.ps1                 # 同时启动后端(--web) 与 Vite 开发服务器
#   .\scripts\dev.ps1 -BackendOnly
#   .\scripts\dev.ps1 -FrontendOnly
#
# 两个窗口分别运行，便于查看日志。关闭窗口即停止对应进程。

[CmdletBinding()]
param(
    [switch]$BackendOnly,
    [switch]$FrontendOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path $python)) {
    throw "未找到虚拟环境：$python"
}

if (-not $FrontendOnly) {
    Write-Host '启动后端：http://127.0.0.1:5000  （API 文档 /api/v2/docs）' -ForegroundColor Cyan
    Start-Process -FilePath $python `
        -ArgumentList '-m', 'mindmath', '--web', '--dev', '--no-browser', '--port', '5000' `
        -WorkingDirectory $root
}

if (-not $BackendOnly) {
    Write-Host '启动前端：http://127.0.0.1:5173  （已代理 /api 到 5000）' -ForegroundColor Cyan
    Start-Process -FilePath 'npm' -ArgumentList 'run', 'dev' `
        -WorkingDirectory (Join-Path $root 'web')
}

Write-Host ''
Write-Host '提示：前端开发时，浏览器访问 5173 不会带令牌。' -ForegroundColor Yellow
Write-Host '若需调用受保护端点，请从后端日志里取 token，或直接用桌面模式验证。' -ForegroundColor Yellow
