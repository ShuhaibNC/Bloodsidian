# Run after building dist/bloodsidian.exe. Keep the real task and Start menu untouched.
[CmdletBinding()]
param([string]$Binary = (Join-Path $PSScriptRoot '..\dist\bloodsidian.exe'))
$ErrorActionPreference = 'Stop'
$installer = Join-Path $PSScriptRoot 'Install-Bloodsidian.ps1'
$version = (Get-Item -LiteralPath $Binary).VersionInfo.ProductVersion
$hash = (Get-FileHash -LiteralPath $Binary).Hash.ToLowerInvariant()
$sandbox = Join-Path $env:TEMP ('bv-installer-' + [guid]::NewGuid())
$previous = $env:LOCALAPPDATA
$mock = @{ Task = $null; Registrations = 0; Lookups = 0 }

function Invoke-RestMethod {
    $url = "https://github.com/ShuhaibNC/Bloodsidian/releases/download/v$version/bloodsidian.exe"
    $asset = @{ name = 'bloodsidian.exe'; state = 'uploaded'; digest = "sha256:$hash"; browser_download_url = $url }
    @{ draft = $false; prerelease = $false; tag_name = "v$version"; assets = @($asset) }
}
function Invoke-WebRequest([string]$OutFile) { Copy-Item -LiteralPath $Binary -Destination $OutFile }
function New-Object([string]$ComObject) {
    if ($ComObject -ne 'WScript.Shell') { throw "Unexpected COM object $ComObject" }
    $shell = [pscustomobject]@{}
    $shell | Add-Member ScriptMethod CreateShortcut {
        $link = [pscustomobject]@{ TargetPath = ''; WorkingDirectory = '' }
        $link | Add-Member ScriptMethod Save {}
        $link
    }
    $shell
}
function Get-ScheduledTask {
    $mock.Lookups++
    $mock.Task
}
function Register-ScheduledTask($TaskName, $Action, $Trigger, $Principal, $Settings, [switch]$Force) {
    $expected = 'Bloodsidian Update ' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    if ($TaskName -ne $expected -or !$Force) { throw 'Expected a per-user task' }
    $mock.Task = New-ScheduledTask -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings
    $mock.Registrations++
}
function Disable-ScheduledTask($InputObject) { $InputObject.Settings.Enabled = $false }

try {
    $env:LOCALAPPDATA = $sandbox
    & $installer -NoAutoUpdate
    & $installer -AutoUpdate:$false
    if ($mock.Registrations) { throw 'Opt-out registered a task' }
    & $installer
    $copy = Join-Path $sandbox 'Programs\Bloodsidian\Install-Bloodsidian.ps1'
    if ($mock.Registrations -ne 1 -or !$mock.Task.Settings.Enabled -or !(Test-Path -LiteralPath $copy)) {
        throw 'Default installation did not enable updates'
    }
    $triggers = $mock.Task.Triggers
    if ($triggers.Count -ne 2 -or !$triggers[0].UserId -or $triggers[1].DaysInterval -ne 1 -or
        ([datetimeoffset]$triggers[1].StartBoundary).LocalDateTime.TimeOfDay -ne [timespan]::FromHours(12) -or
        !$mock.Task.Actions[0].Arguments.EndsWith('"' + $copy + '" -UpdateOnly')) {
        throw 'Expected a sign-in check and a daily check at noon'
    }
    $before = $mock.Lookups
    & $copy -CheckOnly
    & $copy -UpdateOnly
    if ($before -ne $mock.Lookups -or $mock.Registrations -ne 1) { throw 'Background check touched scheduling' }
    & $installer -NoAutoUpdate
    if ($mock.Task.Settings.Enabled) { throw 'Existing task still enabled' }
    & $installer
    if ($mock.Task.Settings.Enabled) { throw 'Reinstall reactivated disabled task' }
    & $installer -AutoUpdate
    if (!$mock.Task.Settings.Enabled -or $mock.Registrations -ne 2) { throw 'Explicit enable failed' }
    Write-Output 'Installer checks passed.'
} finally {
    $env:LOCALAPPDATA = $previous
    if (Test-Path -LiteralPath $sandbox) { Remove-Item -LiteralPath $sandbox -Recurse -Force }
}
