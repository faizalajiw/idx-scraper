$ErrorActionPreference = 'Stop'
$mlRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$mlLogs = Join-Path $env:LOCALAPPDATA 'MarketLabs\closing'
New-Item -ItemType Directory -Force -Path $mlLogs | Out-Null
$mlLog = Join-Path $mlLogs ((Get-Date -Format 'yyyy-MM-dd') + '.log')
Get-ChildItem -LiteralPath $mlLogs -Filter '*.log' | Where-Object LastWriteTime -LT (Get-Date).AddDays(-30) | Remove-Item
& "$mlRoot\.venv\Scripts\python.exe" -u "$PSScriptRoot\local_closing.py" --scheduled --not-before 2026-12-24 *>> $mlLog
exit $LASTEXITCODE
