$ErrorActionPreference = 'Stop'
$mlAction = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSScriptRoot\local-closing.ps1`"" -WorkingDirectory $PSScriptRoot
$mlTriggers = @('17:50', '19:10', '21:40', '22:50') | ForEach-Object {
    $mlTrigger = New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $_
    $mlTrigger.StartBoundary = '2026-12-24T' + $_ + ':00'
    $mlTrigger
}
$mlPrincipal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$mlSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 35)
Register-ScheduledTask -TaskName 'Market Labs Local Closing' -Action $mlAction -Trigger $mlTriggers -Principal $mlPrincipal -Settings $mlSettings -Description 'Fetch IDX closing locally and transfer through Tailscale. Active from 24 December 2026. Logs in LOCALAPPDATA\MarketLabs\closing.' -Force | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName 'Market Labs Local Closing' | Select-Object NextRunTime, LastRunTime, LastTaskResult
