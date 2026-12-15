<#
注册 Windows 定时任务，让 check_signal.py 自动跑（宠物没开的时候用）：
  「信号助手-收盘检查」  工作日 15:10，收盘后的正式提醒
  「信号助手-盘中预检」  工作日 09:45 起每 30 分钟一次，盘中提醒（标注"未确认"）

平时一直开着桌面宠物（pet.py）的话用不到它。

用法（在 PowerShell 里，或右键"使用 PowerShell 运行"）：
  powershell -ExecutionPolicy Bypass -File setup_task.ps1                注册两个任务
  powershell -ExecutionPolicy Bypass -File setup_task.ps1 -NoLive        只要收盘提醒，不要盘中预检
  powershell -ExecutionPolicy Bypass -File setup_task.ps1 -Unregister    删除这两个任务
  powershell -ExecutionPolicy Bypass -File setup_task.ps1 -DryRun        只检查、不真的注册
#>
param(
    [string]$Python = "C:\ProgramData\anaconda3\pythonw.exe",
    [switch]$NoLive,
    [switch]$Unregister,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "check_signal.py"
$weekdays = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"
$names = "信号助手-收盘检查", "信号助手-盘中预检"

if ($Unregister) {
    foreach ($name in $names) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    }
    Write-Host "已删除定时任务：$($names -join '、')"
    return
}
if (-not (Test-Path $Python)) { throw "找不到 Python：$Python。用 -Python 参数指定 pythonw.exe 的路径。" }
if (-not (Test-Path $script)) { throw "找不到脚本：$script" }

function Register-Check([string]$name, [string]$argument, $trigger) {
    $action = New-ScheduledTaskAction -Execute $Python -Argument "`"$script`" $argument" -WorkingDirectory $PSScriptRoot
    if ($DryRun) {
        Write-Host "[试运行] 会注册任务「$name」：$Python $argument"
        return
    }
    # 不带 -User / -Principal，所以是"只在用户登录时运行"，通知才能弹出来，也不需要管理员权限
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger `
        -Description "同花顺指标信号提醒（命令行版）" -Force | Out-Null
    Write-Host "已注册定时任务「$name」"
}

$close = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $weekdays -At "15:10"
Register-Check $names[0] "" $close

if (-not $NoLive) {
    # 09:45 开始、每 30 分钟一次、持续 5 小时（到 14:45），只覆盖交易时段
    $live = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $weekdays -At "09:45"
    $live.Repetition = (New-ScheduledTaskTrigger -Once -At "09:45" `
        -RepetitionInterval (New-TimeSpan -Minutes 30) `
        -RepetitionDuration (New-TimeSpan -Hours 5)).Repetition
    Register-Check $names[1] "--live" $live
}
