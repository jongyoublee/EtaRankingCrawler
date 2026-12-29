# 매일 08:30부터 10분마다 오늘 랭킹이 올라왔는지 확인하고, 받으면 그날은 더 받지 않는다. 해제: schedule.ps1 -Remove
# 근거: 랭킹 갱신 08:13~08:28, TWHomeDB에 올라오는 시각 08:26~08:35가 대부분 (2026년 10~12월). 늦는 날이 있어 밤까지 반복한다.
# 이 폴더를 옮기거나 지우면 새 위치에서 다시 실행해야 한다.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'EtaNickTracker'
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; "Removed: $name"; return }
$pythonw = Join-Path (Split-Path (Get-Command python).Source) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found: $pythonw" }
$action   = New-ScheduledTaskAction -Execute $pythonw -Argument 'tracker.py auto' -WorkingDirectory $PSScriptRoot
$trigger  = New-ScheduledTaskTrigger -Daily -At '08:30'
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At '08:30' -RepetitionInterval (New-TimeSpan -Minutes 10) -RepetitionDuration (New-TimeSpan -Hours 15 -Minutes 20)).Repetition
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
"Registered: $name (daily 08:30, every 10 min until today's ranking arrives) -> $PSScriptRoot"
