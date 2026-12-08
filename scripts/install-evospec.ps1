#Requires -Version 5.1
[CmdletBinding()]
param([string]$Version)

$ErrorActionPreference = 'Stop'
$repo = 'Edulynch/OpenCode-EvoSpec'
$stable = '\Av(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\z'
$launcherHeader = '@echo off' + "`r`n" + 'setlocal DisableDelayedExpansion' + "`r`n"
$launcher = $launcherHeader + '"%~dp0..\current.cmd" %*' + "`r`n"
$launcherTemplate = $launcherHeader + '"%~dp0versions\__TAG__\evospec\evospec.exe" %*' + "`r`n"

function Get-ReleaseFile([string]$Url, [string[]]$Options = @()) {
    & curl.exe -q --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 300 @Options -- $Url
    if ($LASTEXITCODE -ne 0) { throw "Unable to download $Url (curl exit $LASTEXITCODE)." }
}

function Get-ExistingItem([string]$Path) {
    try { Get-Item -Force -LiteralPath $Path }
    catch [System.Management.Automation.ItemNotFoundException] {}
}

function Get-ProfileDirectory([IntPtr]$Token) {
    $api = Add-Type -Namespace EvoSpec -Name InstallProfile -PassThru -MemberDefinition @'
[DllImport("userenv.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
public static extern bool GetUserProfileDirectoryW(IntPtr token, System.Text.StringBuilder path, ref uint size);
'@
    $size = [uint32]32768
    $path = [Text.StringBuilder]::new([int]$size)
    if (!$api::GetUserProfileDirectoryW($Token, $path, [ref]$size)) {
        throw 'Could not verify the installing Windows user profile.'
    }
    $profile = $path.ToString()
    if ($profile -notmatch '\A[A-Z]:\\' -or !$env:USERPROFILE -or
        $profile -ne [IO.Path]::GetFullPath($profile) -or $profile -ne $env:USERPROFILE -or
        $profile -eq [IO.Path]::GetPathRoot($profile)) {
        throw 'Expected the current Windows user profile at a canonical local path.'
    }
    return $profile
}

function Assert-LocalVolume([string]$Root) {
    $drive = [IO.DriveInfo]::new($Root)
    if ($drive.DriveType -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS') {
        throw 'Expected a fixed local NTFS install volume.'
    }
    # A substituted drive can hide ancestors from a lexical walk.
    $device = Add-Type -Namespace EvoSpec -Name InstallVolume -PassThru -MemberDefinition @'
[DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
public static extern uint QueryDosDevice(string drive, System.Text.StringBuilder target, uint capacity);
[DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
public static extern bool MoveFileExW(string source, string destination, uint flags);
'@
    $target = [Text.StringBuilder]::new(1024)
    if (!$device::QueryDosDevice($Root.TrimEnd('\'), $target, $target.Capacity) -or
        $target.ToString() -notmatch '\A\\Device\\HarddiskVolume[0-9]+\z') {
        throw 'Could not verify a direct local install volume.'
    }
    return $device
}

function Assert-Directory([string]$Path, [switch]$Owned, [switch]$Ancestor) {
    $item = Get-ExistingItem $Path
    if (!$item -or !$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unsafe install directory: $Path"
    }
    Assert-PathAcl $Path -Owned:$Owned -Ancestor:$Ancestor
}

function Assert-OwnedFile([string]$Path) {
    $item = Get-ExistingItem $Path
    if (!$item -or $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unsafe install file: $Path"
    }
    Assert-PathAcl $Path -Owned
}

function Assert-PathAcl([string]$Path, [switch]$Owned, [switch]$Ancestor) {
    try {
        $acl = Get-Acl -LiteralPath $Path
        $descriptor = [Security.AccessControl.RawSecurityDescriptor]::new($acl.GetSecurityDescriptorBinaryForm(), 0)
    }
    catch { throw 'Could not verify install directory ACL.' }
    if ($null -eq $descriptor.DiscretionaryAcl) { throw 'Unsafe install directory ACL: null DACL.' }
    if ($descriptor.Owner.Value -notin $trustedOwners -or
        ($Owned -and $descriptor.Owner.Value -notin @($userSid.Value, $administratorsSid))) {
        throw 'Unsafe install directory ownership: owner mismatch.'
    }

    # Only read/execute rights are harmless on the runtime path. A higher,
    # already non-empty ancestor can also allow adding unrelated subdirectories.
    $allowed = 0xA0000000 -bor [int][Security.AccessControl.FileSystemRights]::ReadAndExecute -bor
        [int][Security.AccessControl.FileSystemRights]::Synchronize
    if ($Ancestor) { $allowed = $allowed -bor [int][Security.AccessControl.FileSystemRights]::CreateDirectories }
    foreach ($ace in $descriptor.DiscretionaryAcl) {
        if ($ace -isnot [Security.AccessControl.CommonAce] -or $ace.AceType -notin @('AccessAllowed', 'AccessDenied')) {
            throw 'Unsupported install directory ACL.'
        }
        if (([int]$ace.AceFlags -band [int][Security.AccessControl.AceFlags]::InheritOnly) -or
            $ace.AceType -eq 'AccessDenied') { continue }
        if ($ace.SecurityIdentifier.Value -notin $trustedOwners -and ($ace.AccessMask -band (-bnot $allowed))) {
            throw ("Unsafe install directory ACL: write grant to an untrusted principal.`n" +
                "For manual installation, get the Windows x86_64 ZIP and SHA256SUMS from the same official stable EvoSpec release. " +
                "Verify the ZIP against SHA256SUMS, inspect it, and extract it into a new trusted local directory you own outside the project. " +
                "Run evospec.exe by full path with --version. No elevation, ACL changes, or PATH edits are needed.`n" +
                "https://github.com/$repo/blob/master/docs/standalone-cli.md#manual-archive-installation")
        }
    }
}

function Assert-InstallAncestors([string]$Path) {
    $ancestors = [Collections.Generic.Stack[string]]::new()
    for ($dir = [IO.DirectoryInfo]::new($Path).Parent; $dir; $dir = $dir.Parent) { $ancestors.Push($dir.FullName) }
    foreach ($ancestor in $ancestors) { Assert-Directory $ancestor -Ancestor }
    Assert-Directory $Path
}

function New-PrivateDirectory([string]$Path) {
    $security = [Security.AccessControl.DirectorySecurity]::new()
    $security.SetSecurityDescriptorSddlForm("O:$($userSid.Value)D:P(A;OICI;FA;;;$($userSid.Value))(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)")
    if ($PSVersionTable.PSEdition -eq 'Desktop') {
        $null = [IO.Directory]::CreateDirectory($Path, $security)
    }
    else {
        $null = [IO.FileSystemAclExtensions]::CreateDirectory($security, $Path)
    }
    Assert-Directory $Path -Owned
}

function Get-SavedUserPath {
    $key = Get-Item -LiteralPath 'HKCU:\Environment'
    try {
        if ($key.GetValueNames() -notcontains 'Path') { return @{ Value = ''; Kind = 'String' } }
        $kind = $key.GetValueKind('Path')
        if ($kind -notin @('String', 'ExpandString')) { throw 'Unsupported user PATH type.' }
        return @{ Value = $key.GetValue('Path', '', 'DoNotExpandEnvironmentNames'); Kind = $kind }
    }
    finally { $key.Close() }
}

function Register-EvoSpecCommand([string]$Bin, [switch]$CheckOnly) {
    $command = Join-Path $Bin 'evospec.cmd'
    $existing = Get-Command -Name evospec -ListImported -ErrorAction SilentlyContinue
    if ($existing -and ($existing.CommandType -ne 'Application' -or $existing.Path -ne $command)) {
        throw 'This shell already resolves another evospec command.'
    }
    if ($Bin -match '[;%"\x00-\x1f]') {
        throw 'The install path cannot be registered safely.'
    }
    $pathExt = $env:PATHEXT -split ';'
    if ($pathExt -notcontains '.CMD') { throw 'This shell does not list .CMD in PATHEXT.' }
    $saved = Get-SavedUserPath
    $expanded = if ($saved.Kind -eq 'ExpandString') { [Environment]::ExpandEnvironmentVariables($saved.Value) } else { $saved.Value }
    $registered = $false
    $extensions = @('.exe', '.cmd', '.bat', '.com', '.ps1') + $pathExt
    foreach ($extension in $extensions) {
        if ($extension -ne '.cmd' -and $extension -match '\A\.[A-Za-z0-9]+\z' -and
            (Get-ExistingItem (Join-Path $Bin "evospec$extension"))) {
            throw 'The stable command directory contains another evospec command.'
        }
    }
    foreach ($entry in ($expanded -split ';')) {
        $dir = $entry.Trim()
        if (!$dir) { continue }
        if ($dir -match '\A"[^"]+"\z') { $dir = $dir.Substring(1, $dir.Length - 2) }
        if ($dir -notmatch '\A[A-Z]:[\\/]' -or $dir -match '[%"\x00-\x1f]') {
            throw 'An existing user PATH entry could not be checked safely.'
        }
        if ([IO.Path]::GetFullPath($dir).TrimEnd('\', '/') -eq $Bin) {
            $registered = $true
            continue
        }
        foreach ($extension in $extensions) {
            if ($extension -match '\A\.[A-Za-z0-9]+\z' -and (Get-ExistingItem (Join-Path $dir "evospec$extension"))) {
                throw 'The saved user PATH contains another evospec command.'
            }
        }
    }
    if (!$registered) {
        $value = if ($saved.Value) { "$($saved.Value);$Bin" } else { $Bin }
        if ($value.Length -ge 32767) { throw 'The user PATH would be too long.' }
    }
    if ($CheckOnly) { return $registered }
    if (!$registered) {
        # Preserve the original text and registry type; notify desktop launchers, not this shell.
        $notify = Add-Type -Namespace EvoSpec -Name EnvironmentNotice -PassThru -MemberDefinition @'
[DllImport("user32.dll", CharSet=CharSet.Unicode)]
public static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, UIntPtr wParam,
    string setting, uint flags, uint timeout, out UIntPtr result);
'@
        $current = Get-SavedUserPath
        if ($current.Value -cne $saved.Value -or $current.Kind -ne $saved.Kind) {
            throw 'The user PATH changed during installation.'
        }
        Set-ItemProperty -LiteralPath 'HKCU:\Environment' -Name Path -Value $value -Type $saved.Kind
        Write-Output "Added to user PATH: $Bin"
        $result = [UIntPtr]::Zero
        if ($notify::SendMessageTimeout([IntPtr]0xffff, 0x1a, [UIntPtr]::Zero, 'Environment', 2, 1000, [ref]$result) -eq [IntPtr]::Zero) {
            Write-Warning 'User PATH was saved but notification was not confirmed; sign out and back in if needed.'
        }
    }
    Write-Output 'Open a new shell from the desktop and run evospec --version. This shell was not changed.'
}

function Assert-NativeRuntime([string]$Path, [string]$Tag) {
    Assert-Directory $Path -Owned
    $internal = Join-Path $Path '_internal'
    Assert-Directory $internal -Owned
    $marker = Join-Path $internal '.project-version'
    Assert-OwnedFile $marker
    if ([IO.File]::ReadAllText($marker) -cne $Tag) { throw 'Native archive version disagrees with release tag.' }
    foreach ($name in @('evospec.exe', 'evospec-agent.exe', 'evospec-agent-protocol.exe')) {
        Assert-OwnedFile (Join-Path $Path $name)
    }
}

function Test-RegisteredLauncher([string]$Command) {
    $item = Get-ExistingItem $Command
    if (!$item) { return $false }
    Assert-OwnedFile $Command
    if ($item.Length -ne $launcher.Length -or [IO.File]::ReadAllText($Command) -cne $launcher) {
        throw 'Refusing to replace a foreign evospec command.'
    }
    return $true
}

function Get-ActiveTag([string]$Reference, [string]$Versions) {
    $item = Get-ExistingItem $Reference
    if (!$item) { return }
    Assert-OwnedFile $Reference
    if ($item.Length -gt 256) { throw 'Unsafe active runtime reference.' }
    $contents = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($Reference))
    if ($contents -cnotmatch 'versions\\(v[0-9.]+)\\evospec\\') { throw 'Unsafe active runtime reference.' }
    $current = $Matches[1]
    if ($current -cnotmatch $stable -or $contents -cne $launcherTemplate.Replace('__TAG__', $current)) {
        throw 'Unsafe active runtime reference.'
    }
    $versionDirectory = Join-Path $Versions $current
    Assert-Directory $versionDirectory -Owned
    Assert-NativeRuntime (Join-Path $versionDirectory 'evospec') $current
    return $current
}

function Assert-SameRuntimeTree([string]$Expected, [string]$Existing) {
    Assert-Directory $Existing -Owned
    $entries = @(Get-ChildItem -LiteralPath $Expected -Force)
    if (@(Get-ChildItem -LiteralPath $Existing -Force).Count -ne $entries.Count) {
        throw "Existing destination does not match the verified candidate: $Existing"
    }
    foreach ($entry in $entries) {
        $target = Join-Path $Existing $entry.Name
        $observed = Get-ExistingItem $target
        if (!$observed -or $observed.Name -cne $entry.Name) {
            throw "Existing destination does not match the verified candidate: $target"
        }
        if ($entry.PSIsContainer) { Assert-SameRuntimeTree $entry.FullName $target }
        else {
            Assert-OwnedFile $target
            if ($observed.Length -ne $entry.Length -or
                (Get-FileHash -LiteralPath $target).Hash -cne (Get-FileHash -LiteralPath $entry.FullName).Hash) {
                throw "Existing destination does not match the verified candidate: $target"
            }
        }
    }
}

function Compare-StableTag([string]$Left, [string]$Right) {
    $a = $Left.Substring(1).Split('.')
    $b = $Right.Substring(1).Split('.')
    for ($i = 0; $i -lt 3; $i++) {
        $result = $a[$i].Length.CompareTo($b[$i].Length)
        if (!$result) { $result = [string]::CompareOrdinal($a[$i], $b[$i]) }
        if ($result) { return $result }
    }
    return 0
}

function Expand-NativeBundle([string]$Zip, [string]$Destination, [string]$Tag) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($Zip)
    try {
        $required = @('evospec/evospec.exe', 'evospec/evospec-agent.exe', 'evospec/evospec-agent-protocol.exe',
            'evospec/_internal/LICENSE', 'evospec/_internal/.project-version',
            'evospec/_internal/install-evospec.ps1', 'evospec/_internal/install-evospec.sh')
        $files = @{}
        $spellings = @{}
        $parents = @{}
        foreach ($entry in $archive.Entries) {
            $name = $entry.FullName
            if ($entry.ExternalAttributes -notin (0x81A40000, 0x81ED0000) -or
                ($name -cnotin $required -and !$name.StartsWith('evospec/_internal/', [StringComparison]::Ordinal))) {
                throw 'Unsafe native archive layout or member type.'
            }
            $prefix = ''
            foreach ($part in $name.Split('/')) {
                if ($part -cnotmatch '\A[A-Za-z0-9._-]+(?<!\.)\z' -or
                    $part -match '\A(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\.|\z)') {
                    throw 'Unsafe native archive path.'
                }
                if ($prefix) { $parents[$prefix] = $true; $prefix += '/' }
                $prefix += $part
                if ($spellings.ContainsKey($prefix) -and $spellings[$prefix] -cne $prefix) {
                    throw 'Ambiguous native archive path.'
                }
                $spellings[$prefix] = $prefix
            }
            if ($files.ContainsKey($name)) { throw 'Duplicate native archive member.' }
            $files[$name] = $entry
        }
        foreach ($name in $required) {
            if (!$files.ContainsKey($name)) { throw "Missing native archive member: $name" }
        }
        foreach ($name in $files.Keys) {
            if ($parents.ContainsKey($name)) { throw 'Native archive file is also a directory.' }
        }
        [IO.Compression.ZipFileExtensions]::ExtractToDirectory($archive, $Destination)
        $marker = [IO.File]::ReadAllBytes((Join-Path $Destination 'evospec/_internal/.project-version'))
        if ([Text.Encoding]::ASCII.GetString($marker) -cne $Tag) {
            throw 'Native archive version disagrees with release tag.'
        }
    }
    finally { $archive.Dispose() }
}

$stage = $null
$installLock = $null
try {
    if ([Environment]::OSVersion.Platform -ne 'Win32NT' -or
        [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
        throw 'Supported platform: Windows x86_64.'
    }
    if ($PSBoundParameters.ContainsKey('Version') -and $Version -cnotmatch $stable) {
        throw 'Expected a stable version of the form vX.Y.Z.'
    }
    $route = if ($Version) { "tags/$Version" } else { 'latest' }
    $release = (Get-ReleaseFile "https://api.github.com/repos/$repo/releases/$route" @('-H', 'Accept: application/vnd.github+json')) |
        Out-String | ConvertFrom-Json
    $tag = $release.tag_name
    if ($release -isnot [pscustomobject] -or $tag -isnot [string] -or $tag -cnotmatch $stable -or
        $release.draft -isnot [bool] -or $release.draft -or
        $release.prerelease -isnot [bool] -or $release.prerelease -or ($Version -and $tag -cne $Version) -or
        $release.assets -isnot [array]) {
        throw 'Expected one published stable EvoSpec release.'
    }

    $zipName = "evospec-$($tag.Substring(1))-windows-x86_64.zip"
    $base = "https://github.com/$repo/releases/download/$tag"
    $payloadNames = @($zipName, "evospec-$($tag.Substring(1))-linux-x86_64.zip",
        'install-evospec.ps1', 'install-evospec.sh')
    if ($release.assets.Count -ne 5) { throw 'Unexpected release asset set.' }
    foreach ($name in ($payloadNames + 'SHA256SUMS')) {
        $assets = @($release.assets | Where-Object { $_.name -ceq $name })
        if ($assets.Count -ne 1 -or $assets[0].state -cne 'uploaded' -or $assets[0].browser_download_url -cne "$base/$name") {
            throw "Missing, ambiguous or unexpected release asset: $name"
        }
    }

    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    try {
        $userSid = $identity.User
        $profile = Get-ProfileDirectory $identity.Token
    }
    finally { $identity.Dispose() }
    if (!$userSid) { throw 'Could not identify the installing Windows user.' }
    $volume = Assert-LocalVolume ([IO.Path]::GetPathRoot($profile))
    # Current user, LocalSystem, built-in Administrators and Windows Modules Installer.
    $administratorsSid = 'S-1-5-32-544'
    $trustedOwners = @($userSid.Value, 'S-1-5-18', $administratorsSid,
        'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
    Assert-InstallAncestors $profile
    $product = Join-Path $profile '.evospec-runtime'
    $versions = Join-Path $product 'versions'
    $commands = Join-Path $product 'bin'
    $command = Join-Path $commands 'evospec.cmd'
    $reference = Join-Path $product 'current.cmd'
    foreach ($dir in @($product, $versions, $commands)) {
        if (Get-ExistingItem $dir) { Assert-Directory $dir -Owned }
        else { New-PrivateDirectory $dir }
    }
    $lockPath = Join-Path $product '.install-lock'
    if (Get-ExistingItem $lockPath) {
        Assert-OwnedFile $lockPath
        $installLock = [IO.File]::Open($lockPath, 'Open', 'ReadWrite', 'None')
    }
    else {
        $installLock = [IO.File]::Open($lockPath, 'CreateNew', 'ReadWrite', 'None')
    }
    if ($installLock.Length) { throw 'Unexpected install lock contents.' }
    $null = Register-EvoSpecCommand $commands -CheckOnly
    $registered = Test-RegisteredLauncher $command
    $current = Get-ActiveTag $reference $versions
    if ($registered -and !$current) { throw 'Missing active runtime reference.' }
    if ($registered -and $tag -ceq $current) {
        Write-Output "EvoSpec $tag is already current."
        return
    }
    if ($current -and (Compare-StableTag $tag $current) -lt 0) {
        throw "Refusing to downgrade from $current to $tag."
    }
    $destination = Join-Path $versions $tag
    $occupied = Get-ExistingItem $destination
    if ($occupied -and (!$occupied.PSIsContainer -or ($occupied.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw "Refusing to overwrite existing destination: $destination"
    }
    $scratch = Join-Path $versions ".stage-$([guid]::NewGuid())"
    if (Get-ExistingItem $scratch) { throw "Refusing to overwrite existing stage: $scratch" }
    New-PrivateDirectory $scratch
    $stage = $scratch

    $sums = Join-Path $stage 'SHA256SUMS'
    Get-ReleaseFile "$base/SHA256SUMS" @('--output', $sums)
    $digests = @{}
    foreach ($line in [IO.File]::ReadAllLines($sums)) {
        if ($line -cnotmatch '\A([A-Fa-f0-9]{64})  ([A-Za-z0-9._-]+)\z') { throw 'Malformed SHA256SUMS record.' }
        if ($Matches[2] -cnotin $payloadNames -or $digests.ContainsKey($Matches[2])) {
            throw 'Unexpected or ambiguous SHA256SUMS record.'
        }
        $digests[$Matches[2]] = $Matches[1]
    }
    if ($digests.Count -ne $payloadNames.Count) { throw 'Incomplete SHA256SUMS records.' }
    $zip = Join-Path $stage $zipName
    Get-ReleaseFile "$base/$zipName" @('--output', $zip)
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $digests[$zipName]) { throw 'SHA-256 mismatch.' }

    $payload = Join-Path $stage 'payload'
    New-PrivateDirectory $payload
    New-PrivateDirectory (Join-Path $payload 'evospec')
    Expand-NativeBundle $zip $payload $tag
    $candidate = Join-Path $payload 'evospec'
    Assert-NativeRuntime $candidate $tag
    $installer = Join-Path $candidate '_internal/install-evospec.ps1'
    $record = Join-Path $candidate '_internal/.installer-sha256'
    if (Get-ExistingItem $record) { throw 'Unexpected installer checksum in the native archive.' }
    Assert-OwnedFile $installer
    [IO.File]::WriteAllText($record, (Get-FileHash -LiteralPath $installer).Hash.ToLowerInvariant(), [Text.Encoding]::ASCII)
    Push-Location -LiteralPath $candidate
    try {
        try { $reported = & (Join-Path $candidate 'evospec.exe') --version }
        catch { throw "Native archive executable did not report the selected version: $($_.Exception.Message)" }
    }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0 -or $reported -isnot [string] -or $reported -cne $tag.Substring(1)) {
        throw 'Native archive executable did not report the selected version.'
    }
    Assert-InstallAncestors $profile
    foreach ($dir in @($product, $versions, $commands, $stage, $payload)) {
        Assert-Directory $dir -Owned
    }
    if ((Test-RegisteredLauncher $command) -ne $registered) { throw 'Active command changed during installation.' }
    if (!(Register-EvoSpecCommand $commands -CheckOnly)) { Register-EvoSpecCommand $commands }
    if (Get-ExistingItem $destination) { Assert-SameRuntimeTree $payload $destination }
    else { [IO.Directory]::Move($payload, $destination) }
    $bin = Join-Path $destination 'evospec'
    Assert-Directory $destination -Owned
    Assert-NativeRuntime $bin $tag
    if ((Get-ActiveTag $reference $versions) -cne $current) { throw 'Active runtime reference changed during installation.' }
    $pending = Join-Path $stage 'current.cmd'
    [IO.File]::WriteAllText($pending, $launcherTemplate.Replace('__TAG__', $tag), [Text.Encoding]::ASCII)
    Assert-OwnedFile $pending
    if ($current) {
        # Only the reference in the private runtime tree is replaceable.
        if (!$volume::MoveFileExW($pending, $reference, 1)) { throw 'Could not atomically switch the active runtime.' }
    }
    else {
        [IO.File]::Move($pending, $reference)
    }
    if (!$registered) {
        $public = Join-Path $stage 'evospec.cmd'
        [IO.File]::WriteAllText($public, $launcher, [Text.Encoding]::ASCII)
        Assert-OwnedFile $public
        [IO.File]::Move($public, $command)
    }
    Write-Output "Installed EvoSpec $tag in $bin"
    Write-Output "Full-path fallback: `"$bin\evospec.exe`""
}
catch {
    [Console]::Error.WriteLine("EvoSpec install: $($_.Exception.Message)")
    exit 1
}
finally {
    if ($stage) {
        try {
            Assert-InstallAncestors $profile
            foreach ($dir in @($product, $versions, $stage)) { Assert-Directory $dir -Owned }
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
        catch { Write-Warning "Could not safely clean up the staging directory: $stage" }
    }
    if ($installLock) { $installLock.Dispose() }
}
