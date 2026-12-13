# Starts the dashboard server in WSL (if it is not running yet) and opens it in the browser.
# Usage (from WSL, in the repo root): powershell.exe -ExecutionPolicy Bypass -File scripts/open-dashboard.ps1
param(
    [string]$Distro = "Ubuntu",
    [string]$RepoPath = "/home/rurute/workspaces/ro-market-tracker",
    [int]$Port = 8765
)
$ErrorActionPreference = "Stop"
# 127.0.0.1, not localhost: Windows tries ::1 first and WSL forwards only IPv4, so localhost waits ~2 s per try.
$url = "http://127.0.0.1:$Port/"

function Test-Dashboard {
    try {
        Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 2 | Out-Null
        return $true
    } catch {
        return $false
    }
}

if (-not (Test-Dashboard)) {
    # Windows PowerShell 5.1 joins -ArgumentList elements with spaces and adds no quotes,
    # so the sh -c script is wrapped in literal double quotes to reach wsl.exe as one argument.
    $serve = "cd '$RepoPath' && exec /usr/bin/python3 -m rotracker serve --port $Port"
    Start-Process wsl.exe -ArgumentList @("-d", $Distro, "--", "sh", "-c", ('"' + $serve + '"')) -WindowStyle Minimized

    $ready = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-Dashboard) { $ready = $true; break }
    }
    if (-not $ready) {
        [Console]::Error.WriteLine("The dashboard did not start within 10 seconds (port $Port). Check logs/ in the repo.")
        exit 1
    }
}
Start-Process $url
