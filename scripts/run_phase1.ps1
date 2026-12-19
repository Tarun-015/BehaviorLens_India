# Phase 1 data collection: one command, every free source, logged.
#
#   powershell -ExecutionPolicy Bypass -File scripts\run_phase1.ps1
#
# What it does (each step is resumable; re-running skips finished work):
#   1. opens a second, minimised window that scans Reddit subreddits month by month (Arctic Shift)
#   2. here: Play Store forward pass for all 25 brands (~3.5-4 h), then one backfill pass for the
#      focus categories quick_commerce + fintech (~1.5 h)
#   3. here: YouTube, if YOUTUBE_API_KEY is set in .env (stops cleanly when the daily quota is spent)
#   4. writes docs\coverage.md + docs\coverage.csv and prints `bl stats`
#
# Logs:   logs\<part>_<timestamp>.log   and a one-line-per-step logs\status.txt
# Stop:   Ctrl+C in either window. Finished months and resume points are kept.
# Keep the PC awake and online; closing a window stops that part.

param(
    [ValidateSet("all", "play", "reddit", "youtube", "deep")]
    [string]$Part = "all",
    [string]$Stamp = (Get-Date -Format "yyyyMMdd_HHmm")
)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Bl = Join-Path $Root ".venv\Scripts\bl.exe"
if (-not (Test-Path $Bl)) { Write-Error "Not installed: run 'uv pip install -e .[dev]' first"; exit 1 }

New-Item -ItemType Directory -Force (Join-Path $Root "logs") | Out-Null
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:COLUMNS = "160"

$Categories = @("quick_commerce", "fintech", "food_delivery", "ecommerce", "edtech", "mobility", "travel")
$Focus = @("quick_commerce", "fintech")
# Brands whose English timeline has not reached the common window start (2026-01) yet.
# Each gets its own `playstore_max_pages` from brands.yaml. Remove a brand once
# `bl coverage --brand <id>` shows 2026-01; a finished brand would only re-scan done months.
$Deep = @("gpay_in", "flipkart", "blinkit", "swiggy", "paytm", "redbus", "pw", "zomato",
          "zepto", "instamart", "ajio", "bigbasket", "meesho", "myntra", "phonepe")

function Write-Status([string]$Text) {
    $line = "{0}  [{1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Part, $Text
    Add-Content -Path (Join-Path $Root "logs\status.txt") -Value $line -Encoding utf8
    Write-Host $line -ForegroundColor Cyan
}

function Invoke-Bl([string]$LogName, [string[]]$BlArgs) {
    $log = Join-Path $Root "logs\${LogName}_$Stamp.log"
    Write-Status ("start: bl " + ($BlArgs -join " "))
    & $Bl @BlArgs 2>&1 | ForEach-Object {
        $text = "$_"
        Write-Host $text
        Add-Content -Path $log -Value $text -Encoding utf8
    }
    Write-Status ("done (exit $LASTEXITCODE): bl " + ($BlArgs -join " "))
}

function Test-YouTubeKey {
    $envFile = Join-Path $Root ".env"
    if (-not (Test-Path $envFile)) { return $false }
    return [bool](Select-String -Path $envFile -Pattern '^\s*YOUTUBE_API_KEY\s*=\s*\S+' -Quiet)
}

if ($Part -eq "all") {
    Write-Status "phase 1 run started (stamp $Stamp)"
    Start-Process powershell -WindowStyle Minimized -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"",
        "-Part", "reddit", "-Stamp", $Stamp)
    Write-Status "Reddit started in a separate minimised window"
}

if ($Part -in @("all", "play")) {
    foreach ($c in $Categories) { Invoke-Bl "playstore" @("playstore", "-c", $c) }
    foreach ($c in $Focus) { Invoke-Bl "playstore" @("playstore", "-c", $c, "--mode", "backfill") }
}

if ($Part -in @("all", "youtube")) {
    if (Test-YouTubeKey) {
        foreach ($c in $Categories) { Invoke-Bl "youtube" @("youtube", "-c", $c) }
    } else {
        Write-Status "YouTube skipped: no YOUTUBE_API_KEY in .env"
    }
}

if ($Part -eq "deep") {
    foreach ($b in $Deep) { Invoke-Bl "playstore_deep" @("playstore", "-b", $b, "--mode", "backfill") }
    Invoke-Bl "summary" @("coverage", "--all", "--export", "docs\coverage.md")
    Write-Status "deep part finished"
}

if ($Part -eq "reddit") {
    # Whole-subreddit scan: one pass per subreddit matches all 25 brands. Keyword search
    # (keyword search is refused with HTTP 422 on busy subreddits like r/india).
    Invoke-Bl "reddit" @("reddit-scan")
    Write-Status "reddit part finished"
}

if ($Part -in @("all", "play", "youtube")) {
    Invoke-Bl "summary" @("coverage", "--all", "--export", "docs\coverage.md")
    Invoke-Bl "summary" @("stats")
    Write-Status "$Part part finished (Reddit may still be running in its own window)"
}
