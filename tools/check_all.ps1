# Full regression gate. Usage: pwsh -File tools/check_all.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$failed = @()
$tests = @(
    "test_app_contract.py",
    "test_ui_asr.py",
    "test_interview_flow.py",
    "test_scoring_v2.py",
    "test_ui_brand.py",
    "test_ui_history_report.py",
    "test_history_backend.py",
    "test_asr_backend.py",
    "test_settings_storage.py",
    "regression.py",
    "e2e.py"
)
foreach ($name in $tests) {
    Write-Host "=== $name ==="
    & python (Join-Path $root "tests\$name")
    if ($LASTEXITCODE -ne 0) { $script:failed += $name }
}
if ($failed.Count) {
    Write-Host "FAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "FULL GATE PASSED" -ForegroundColor Green
