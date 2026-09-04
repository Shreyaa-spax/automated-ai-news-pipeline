# ==============================================================================
# AI News Pipeline - Daily Automated Execution & Scheduler Script
# ==============================================================================
# This script executes the Daily AI News Ingestion Pipeline non-interactively
# and optionally registers a Windows Task Scheduler job to run it daily.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\scripts\schedule_daily.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\schedule_daily.ps1 -RegisterTask
# ==============================================================================

param (
    [switch]$RegisterTask,
    [string]$TaskTime = "06:00"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir

# Change to project root directory
Set-Location -Path $ProjectDir

if ($RegisterTask) {
    Write-Host "=== Registering Windows Task Scheduler Job: AINewsDailyPipeline ===" -ForegroundColor Green
    
    $TaskName = "AINewsDailyPipeline"
    $PythonPath = (Get-Command python).Source
    $Action = New-ScheduledTaskAction -Execute $PythonPath -Argument "main.py daily" -WorkingDirectory $ProjectDir
    $Trigger = New-ScheduledTaskTrigger -Daily -At $TaskTime
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
    Write-Host "Task '$TaskName' registered successfully! Set to run daily at $TaskTime." -ForegroundColor Green
    exit 0
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Starting Automated Daily AI News Pipeline Execution        " -ForegroundColor Cyan
Write-Host " Project Directory: $ProjectDir                             " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# Step 1: Run Daily News Pipeline
Write-Host "`n[1/2] Running Daily News Pipeline (python main.py daily)..." -ForegroundColor Yellow
& python main.py daily

if ($LASTEXITCODE -ne 0) {
    Write-Error "Daily News Pipeline failed with exit code $LASTEXITCODE"
    exit $LASTEXITCODE
}

# Step 2: Run Daily Archival
Write-Host "`n[2/2] Archiving Daily Run Output (python scripts/archive_daily_run.py)..." -ForegroundColor Yellow
& python scripts/archive_daily_run.py

if ($LASTEXITCODE -ne 0) {
    Write-Error "Daily Archival failed with exit code $LASTEXITCODE"
    exit $LASTEXITCODE
}

Write-Host "`n============================================================" -ForegroundColor Green
Write-Host " Daily Pipeline Execution & Archival Completed Successfully!  " -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
