# Porneste MailCleaner automat, la fiecare ora, cat timp esti logat in Windows.
# Oprire: powershell -ExecutionPolicy Bypass -File .\programeaza.ps1 -Opreste
param([switch]$Opreste)
$ErrorActionPreference = 'Stop'
$name = 'MailCleaner'

if ($Opreste) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Host 'Rularea automata este oprita.'
    return
}

$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw "Lipseste $python. Vezi README.md." }
if (-not (Test-Path (Join-Path $PSScriptRoot 'conturi\*\token.json'))) {
    throw 'Conecteaza-te mai intai: .\mailcleaner.cmd login'
}

$action = New-ScheduledTaskAction -Execute $python -Argument '-m mailcleaner run --aplica' -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours 1)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host 'Gata: ruleaza la fiecare ora. Rezultatele sunt in mailcleaner.log.'
