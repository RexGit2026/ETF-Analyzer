param(
    [ValidateSet("Register", "Unregister", "Status")]
    [string]$Action = "Status"
)

$RootDir = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RootDir ".venv\Scripts\python.exe"

$TwTaskName = "ETFAnalyzer_TW_Daily"
$UsTaskName = "ETFAnalyzer_US_Daily"

if ($Action -eq "Status") {
    Write-Host "=== ETF Analyzer Windows 排程狀態 ===" -ForegroundColor Cyan
    foreach ($name in @($TwTaskName, $UsTaskName)) {
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if ($task) {
            $info = Get-ScheduledTaskInfo -TaskName $name
            Write-Host "$name : $($task.State) | 下次執行: $($info.NextRunTime) | 上次結果: $($info.LastTaskResult)"
        } else {
            Write-Host "$name : 尚未註冊" -ForegroundColor Yellow
        }
    }
    exit 0
}

if ($Action -eq "Unregister") {
    foreach ($name in @($TwTaskName, $UsTaskName)) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
        Write-Host "已移除排程：$name"
    }
    exit 0
}

if (-not (Test-Path $Python)) {
    Write-Error "找不到虛擬環境 Python：$Python"
    exit 1
}

$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

# TW Daily: Mon-Fri 17:30
$TwAction = New-ScheduledTaskAction -Execute $Python -Argument "-m backend.cli sync --market TW" -WorkingDirectory $RootDir
$TwTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "17:30"
Register-ScheduledTask -TaskName $TwTaskName -Action $TwAction -Trigger $TwTrigger -Settings $Settings -Force | Out-Null
Write-Host "已註冊台股排程：$TwTaskName （週一至週五 17:30，支援關機補抓）" -ForegroundColor Green

# US Daily: Tue-Sat 07:30
$UsAction = New-ScheduledTaskAction -Execute $Python -Argument "-m backend.cli sync --market US" -WorkingDirectory $RootDir
$UsTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Tuesday,Wednesday,Thursday,Friday,Saturday -At "07:30"
Register-ScheduledTask -TaskName $UsTaskName -Action $UsAction -Trigger $UsTrigger -Settings $Settings -Force | Out-Null
Write-Host "已註冊美股排程：$UsTaskName （週二至週六 07:30，支援關機補抓）" -ForegroundColor Green
