@echo off
rem Double-click to open PowerShell in this project with the .venv environment turned on.
powershell -NoExit -ExecutionPolicy Bypass -Command "Set-Location -LiteralPath '%~dp0'; . .\.venv\Scripts\Activate.ps1; Write-Host 'Risk agent ready. Try: python -m tests.test_offline' -ForegroundColor Green"
