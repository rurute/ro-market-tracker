# Registers (or replaces) the Windows scheduled task that runs the fetch every hour.
# Usage (from WSL): powershell.exe -ExecutionPolicy Bypass -File scripts/register-task.ps1
param(
    [string]$Distro = "Ubuntu",
    [string]$RepoPath = "/home/rurute/workspaces/ro-market-tracker",
    [int]$IntervalHours = 1
)
$ErrorActionPreference = "Stop"
$taskName = "RO market tracker"

$action = New-ScheduledTaskAction -Execute "wsl.exe" -Argument "-d $Distro -- $RepoPath/scripts/run-fetch.sh"
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Hours $IntervalHours)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "Fetch due RO trade items every $IntervalHours hour(s)" -Force | Out-Null

Get-ScheduledTask -TaskName $taskName | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
