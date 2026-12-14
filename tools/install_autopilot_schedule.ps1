param(
    [ValidateSet("status", "install", "remove")]
    [string]$Action = "status",
    [string]$TaskName = "SVP_ZeroTouch_Autopilot",
    [int]$IntervalHours = 6
)

$ErrorActionPreference = "Stop"
$ScriptPath = "D:\social-video-pipeline\tools\run_full_autopilot.cmd"

if ($Action -eq "status") {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Output "[STATUS] Task '$TaskName' chua duoc cai dat."
        exit 0
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Output "[STATUS] Task '$TaskName' | State=$($task.State) | LastRun=$($info.LastRunTime) | NextRun=$($info.NextRunTime)"
    exit 0
}

if ($Action -eq "remove") {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Output "[OK] Da go bo lich chay tu dong '$TaskName'."
    } else {
        Write-Output "[OK] Task '$TaskName' khong ton tai."
    }
    exit 0
}

if ($Action -eq "install") {
    if (-not (Test-Path $ScriptPath)) {
        throw "Khong tim thay script: $ScriptPath"
    }
    $actionObj = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$ScriptPath`"" -WorkingDirectory "D:\social-video-pipeline"
    $triggerObj = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours $IntervalHours)
    $settingsObj = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $TaskName -Action $actionObj -Trigger $triggerObj -Settings $settingsObj -Description "SVP 2-Tier Smart Autopilot (OAuth API + Playwright CDP Fallback)" -Force | Out-Null
    Write-Output "[OK] Da cai dat lich '$TaskName' chay moi $IntervalHours gio."
}
