# 매일 21:00에 추적기를 자동 실행하도록 등록한다. 해제: schedule.ps1 -Remove
# 이 폴더를 옮기거나 지웠다면 새 위치에서 다시 실행해야 한다.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'EtaNickTracker'
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; "Removed: $name"; return }
$pythonw = Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found: $pythonw" }
$action   = New-ScheduledTaskAction -Execute $pythonw -Argument 'tracker.py update' -WorkingDirectory $PSScriptRoot
$trigger  = New-ScheduledTaskTrigger -Daily -At '21:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
"Registered: $name (daily 21:00) -> $PSScriptRoot"
