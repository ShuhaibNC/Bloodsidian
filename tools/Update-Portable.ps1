# Embedded in the Windows release with Get-BloodsidianRelease from the installer.
# The executable path is inherited from the GUI, never interpolated into a command.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$repo = 'ShuhaibNC/Bloodsidian'
$exe = $env:BLOODSIDIAN_PORTABLE_EXE

function Test-PortableTarget {
    if ([IO.File]::Exists($exe + '.no-update')) { return $false }
    $file = Get-Item -LiteralPath $exe
    if ($file.Attributes -band ([IO.FileAttributes]::ReparsePoint -bor [IO.FileAttributes]::ReadOnly)) { return $false }
    # Another window may still be using this copy, or it may have reopened.
    $name = [IO.Path]::GetFileNameWithoutExtension($exe)
    foreach ($process in [Diagnostics.Process]::GetProcessesByName($name)) {
        if ($process.Path -eq $exe) { return $false }
    }
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($exe)
    return $info.ProductName -ceq 'Bloodsidian' -and $info.ProductVersion -ceq $runningVersion
}

if (!(Test-PortableTarget)) { return }
$folder = [IO.Path]::GetDirectoryName($exe)
$backup = $exe + '.previous'
$temp = [IO.Path]::Combine($folder, 'bloodsidian-' + [guid]::NewGuid() + '.tmp')

# One lock per executable. A failed download can be retried on the next exit.
$cache = [IO.Directory]::CreateDirectory((Join-Path $env:LOCALAPPDATA 'Bloodsidian\updates'))
$sha = [Security.Cryptography.SHA256]::Create()
$key = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($exe.ToUpperInvariant())))
$sha.Dispose()
$stamp = Join-Path $cache.FullName ($key + '.check')
$lock = [IO.File]::Open($stamp, 'OpenOrCreate', 'ReadWrite', 'None')
try {
    $age = [datetime]::UtcNow - [IO.File]::GetLastWriteTimeUtc($stamp)
    if ($lock.Length -and $age.TotalHours -ge 0 -and $age.TotalHours -lt 24) { return }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $next = Get-BloodsidianRelease
    if ($next.Version -gt [version]$runningVersion) {
        $original = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
        Invoke-WebRequest -UseBasicParsing -Uri $next.Url -TimeoutSec 120 -OutFile $temp
        if ((Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash -ne $next.Hash) {
            throw 'Bloodsidian download failed SHA-256 verification.'
        }
        $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($temp)
        if ($info.ProductName -cne 'Bloodsidian' -or $info.ProductVersion -cne $next.Version.ToString()) {
            throw 'Unexpected portable binary version.'
        }
        if (!(Test-PortableTarget) -or (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $original) { return }
        if ([IO.File]::Exists($backup)) {
            if (([IO.File]::GetAttributes($backup) -band [IO.FileAttributes]::ReparsePoint) -or
                [Diagnostics.FileVersionInfo]::GetVersionInfo($backup).ProductName -cne 'Bloodsidian') {
                throw 'The backup name is already in use.'
            }
        }
        [IO.File]::Replace($temp, $exe, $backup)
    }
    $lock.WriteByte(1)
} finally {
    $lock.Dispose()
    if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
}
