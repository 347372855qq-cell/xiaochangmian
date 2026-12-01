# Quick gate before every build: static contract + voice regression.
# Usage: pwsh -File tools/check_quick.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$failed = @()

function Run-Test($name) {
    Write-Host "=== $name ==="
    & python (Join-Path $root "tests\$name")
    if ($LASTEXITCODE -ne 0) { $script:failed += $name }
}

Run-Test "test_app_contract.py"
Run-Test "test_ui_asr.py"
Run-Test "test_interview_flow.py"

if ($failed.Count) {
    Write-Host "FAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "QUICK GATE PASSED" -ForegroundColor Green
