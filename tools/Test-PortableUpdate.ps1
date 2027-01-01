# Use an older Windows release as the input and dist/bloodsidian.exe as the update.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Previous,
    [string]$Binary = (Join-Path $PSScriptRoot '..\dist\bloodsidian.exe')
)
$ErrorActionPreference = 'Stop'
$updater = Join-Path $PSScriptRoot 'Update-Portable.ps1'
$runningVersion = (Get-Item -LiteralPath $Previous).VersionInfo.ProductVersion
$latest = [version](Get-Item -LiteralPath $Binary).VersionInfo.ProductVersion
if ($latest -le [version]$runningVersion) { throw 'Previous must be an older release' }
$oldHash = (Get-FileHash -LiteralPath $Previous).Hash
$newHash = (Get-FileHash -LiteralPath $Binary).Hash
$sandbox = Join-Path $env:TEMP ('bv-portable-' + [guid]::NewGuid())
$target = Join-Path $sandbox "Renamed [1] ' copy.exe"
$local = $env:LOCALAPPDATA
$saved = $env:BLOODSIDIAN_PORTABLE_EXE
$mock = @{ Checks = 0; Downloads = 0; Version = $latest; Hash = $newHash }

function Get-BloodsidianRelease {
    $mock.Checks++
    [pscustomobject]@{ Version = $mock.Version; Hash = $mock.Hash; Url = 'https://example.invalid/' }
}
function Invoke-WebRequest([string]$OutFile) {
    $mock.Downloads++
    Copy-Item -LiteralPath $Binary -Destination $OutFile
}
function Assert-PortableRejected([string]$Message) {
    try { & $updater; throw 'Accepted an invalid update' }
    catch { if (!$_.Exception.Message.Contains($Message)) { throw } }
    if ((Get-FileHash -LiteralPath $target).Hash -ne $oldHash -or (Get-ChildItem -LiteralPath $sandbox -Filter '*.tmp')) {
        throw 'Failed update changed the target or left a download behind'
    }
}
try {
    $env:LOCALAPPDATA = [IO.Directory]::CreateDirectory($sandbox).FullName
    $env:BLOODSIDIAN_PORTABLE_EXE = $target
    Copy-Item -LiteralPath $Previous -Destination $target
    [IO.File]::WriteAllText("$target.no-update", '')
    & $updater
    if ($mock.Checks) { throw 'Opt-out contacted GitHub' }
    Remove-Item -LiteralPath "$target.no-update"
    $mock.Hash = '0' * 64
    Assert-PortableRejected 'SHA-256'
    $mock.Hash = $newHash
    $mock.Version = [version]'999.0.0'
    Assert-PortableRejected 'version'
    $mock.Version = $latest
    [IO.File]::WriteAllText("$target.previous", 'unrelated')
    Assert-PortableRejected 'backup name'
    Remove-Item -LiteralPath "$target.previous"
    & $updater
    if ((Get-FileHash -LiteralPath $target).Hash -ne $newHash -or
        (Get-FileHash -LiteralPath "$target.previous").Hash -ne $oldHash) { throw 'Replacement or backup failed' }
    $runningVersion = $latest.ToString()
    $before = $mock.Checks
    & $updater
    if ($mock.Checks -ne $before) { throw 'Repeated the check within 24 hours' }
    $stamp = Get-ChildItem -LiteralPath $sandbox -Recurse -Filter '*.check'
    $stamp.LastWriteTimeUtc = [datetime]::UtcNow.AddDays(-2)
    $mock.Version = [version]'0.0.1'
    $downloads = $mock.Downloads
    & $updater
    if ($mock.Checks -ne $before + 1 -or $mock.Downloads -ne $downloads) { throw 'Daily check or downgrade guard failed' }
    Write-Output 'Portable update checks passed.'
} finally {
    $env:LOCALAPPDATA = $local
    $env:BLOODSIDIAN_PORTABLE_EXE = $saved
    if (Test-Path -LiteralPath $sandbox) { Remove-Item -LiteralPath $sandbox -Recurse -Force }
}
