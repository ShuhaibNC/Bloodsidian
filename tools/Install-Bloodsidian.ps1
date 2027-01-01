# Per-user Windows x64 installer and scheduled updater for the official release.
[CmdletBinding(DefaultParameterSetName='Install')]
param(
    [Parameter(ParameterSetName='Install')][switch]$AutoUpdate = $true,
    [Parameter(ParameterSetName='Install')][switch]$NoAutoUpdate,
    [Parameter(ParameterSetName='Install')][switch]$Associate,
    [Parameter(ParameterSetName='Install')][string]$DefaultVault,
    [Parameter(ParameterSetName='Update',Mandatory)][switch]$UpdateOnly,
    [Parameter(ParameterSetName='Check',Mandatory)][switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$dir = Join-Path $env:LOCALAPPDATA 'Programs\Bloodsidian'
$exe = Join-Path $dir 'bloodsidian.exe'
$repo = 'ShuhaibNC/Bloodsidian'

function Get-BloodsidianRelease {
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases/latest" -TimeoutSec 30 -MaximumRedirection 0
    if ($release.draft -ne $false -or $release.prerelease -ne $false -or
        $release.tag_name -cnotmatch '^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$') {
        throw 'Expected a stable Bloodsidian release.'
    }
    $tag = $release.tag_name
    $url = "https://github.com/$repo/releases/download/$tag/bloodsidian.exe"
    $assets = @($release.assets | Where-Object name -CEQ 'bloodsidian.exe')
    if ($assets.Count -ne 1 -or $assets[0].browser_download_url -cne $url -or
        $assets[0].digest -cnotmatch '^sha256:[a-f0-9]{64}$' -or $assets[0].state -ne 'uploaded') {
        throw 'No verified Windows asset in this release.'
    }
    [pscustomobject]@{ Version = [version]$tag.Substring(1); Url = $url; Hash = $assets[0].digest.Substring(7) }
}

function Get-BloodsidianVersion([string]$Path) {
    $line = & $Path --version | Out-String
    if ($LASTEXITCODE -ne 0 -or $line.Trim() -cnotmatch '^bloodsidian (\d+\.\d+\.\d+)$') {
        throw 'Could not identify the Bloodsidian executable.'
    }
    [version]$Matches[1]
}

function Update-Bloodsidian {
    $next = Get-BloodsidianRelease
    $installed = Test-Path -LiteralPath $exe -PathType Leaf
    if ($UpdateOnly -and !$installed) { return }
    if ($installed) {
        $current = Get-BloodsidianVersion $exe
        if ($next.Version -lt $current) { Write-Output "Keeping newer version $current"; return }
        if ($next.Version -eq $current) {
            if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $next.Hash) {
                throw 'Installed file differs from the release with the same version.'
            }
            Write-Output "Bloodsidian $current is current."
            return
        }
    }
    if ($CheckOnly) { Write-Output "Available: $($next.Version)"; return }
    if (Get-Process -Name bloodsidian -ErrorAction SilentlyContinue | Where-Object Path -EQ $exe) {
        if ($UpdateOnly) { Write-Output 'Busy, will retry at the next check.'; return }
        throw 'Close Bloodsidian before installing.'
    }
    [void][IO.Directory]::CreateDirectory($dir)
    $temp = Join-Path $dir ("download-" + [guid]::NewGuid() + '.exe')
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $next.Url -TimeoutSec 120 -OutFile $temp
        if ((Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash -ne $next.Hash) {
            throw 'Bloodsidian download failed SHA-256 verification.'
        }
        if ((Get-BloodsidianVersion $temp) -ne $next.Version) { throw 'Unexpected binary version.' }
        if ($installed) {
            [IO.File]::Replace($temp, $exe, (Join-Path $dir 'bloodsidian.previous'))
        } else {
            [IO.File]::Move($temp, $exe)
        }
        Write-Output "Installed Bloodsidian $($next.Version)"
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
    }
}

function Set-BloodsidianUpdater([bool]$Enabled, [bool]$Explicit) {
    $user = [Security.Principal.WindowsIdentity]::GetCurrent()
    $name = 'Bloodsidian Update ' + $user.User.Value
    $task = Get-ScheduledTask -TaskPath '\' -TaskName $name -ErrorAction SilentlyContinue
    if (!$Enabled) {
        if ($task -and $task.Settings.Enabled) {
            Disable-ScheduledTask -InputObject $task | Out-Null
        }
        Write-Output 'Automatic updates are off.'
        return
    }
    if (!$Explicit -and $task -and !$task.Settings.Enabled) {
        Write-Output 'Keeping automatic updates off. Use -AutoUpdate to enable them.'
        return
    }
    $script = Join-Path $dir 'Install-Bloodsidian.ps1'
    if ($PSCommandPath -ne $script) { Copy-Item -LiteralPath $PSCommandPath -Destination $script -Force }
    $powershell = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $action = New-ScheduledTaskAction -Execute $powershell -Argument ('-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "' + $script + '" -UpdateOnly')
    $login = New-ScheduledTaskTrigger -AtLogOn -User $user.Name
    $daily = New-ScheduledTaskTrigger -Daily -At '12:00'
    $principal = New-ScheduledTaskPrincipal -UserId $user.Name -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger @($login,$daily) -Principal $principal -Settings $settings -Force | Out-Null
    Write-Output 'Automatic updates are on. Bloodsidian checks at sign-in and daily at noon.'
}

function Register-BloodsidianMarkdown {
    $classes = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Classes')
    $app = 'Bloodsidian.Markdown'
    $classes.CreateSubKey($app).SetValue('', 'Bloodsidian Markdown')
    $classes.CreateSubKey("$app\DefaultIcon").SetValue('', ('"' + $exe + '",0'))
    $classes.CreateSubKey("$app\shell\open\command").SetValue('', ('"' + $exe + '" "%1"'))
    foreach ($ext in '.md','.markdown') {
        $classes.CreateSubKey($ext).SetValue('', $app)
        $classes.CreateSubKey("$ext\OpenWithProgids").SetValue($app, [byte[]]@(), [Microsoft.Win32.RegistryValueKind]::None)
    }
    if (!('BloodsidianShell' -as [type])) {
        Add-Type 'public class BloodsidianShell { [System.Runtime.InteropServices.DllImport("shell32.dll")] public static extern void SHChangeNotify(int e, uint f, System.IntPtr a, System.IntPtr b); }'
    }
    [BloodsidianShell]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)
}

if (![Environment]::Is64BitOperatingSystem) { throw 'Bloodsidian requires 64-bit Windows.' }
if ($NoAutoUpdate -and $PSBoundParameters.ContainsKey('AutoUpdate') -and $AutoUpdate) {
    throw 'Choose either -AutoUpdate or -NoAutoUpdate.'
}
if ($DefaultVault) {
    $folder = Get-Item -LiteralPath $DefaultVault
    if (!$folder.PSIsContainer -or $folder.PSProvider.Name -ne 'FileSystem') { throw 'Choose a vault folder.' }
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Update-Bloodsidian
if ($CheckOnly -or $UpdateOnly) { return }
if ($DefaultVault) {
    $config = [IO.Directory]::CreateDirectory((Join-Path $env:APPDATA 'Bloodsidian'))
    [IO.File]::WriteAllText((Join-Path $config.FullName 'default-vault.txt'), $folder.FullName)
}
$menu = [Environment]::GetFolderPath('Programs')
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $menu 'Bloodsidian.lnk'))
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $dir
$shortcut.Save()
if ($Associate) { Register-BloodsidianMarkdown }
Set-BloodsidianUpdater -Enabled ($AutoUpdate -and !$NoAutoUpdate) -Explicit $PSBoundParameters.ContainsKey('AutoUpdate')
