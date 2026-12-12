from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import unittest
import warnings
import zipfile
from pathlib import Path
from typing import ClassVar, Final, final

from evospec.version import source_version
from tests._tempdir import TemporaryDirectory

ROOT: Final = Path(__file__).resolve().parents[1]
REPO: Final = "Edulynch/OpenCode-EvoSpec"
LAUNCHERS: Final = ("evospec", "evospec-agent", "evospec-agent-protocol")
TEST_TAG: Final = "v1.2.3"

# Intercept the download command in a disposable child, not the installer URL
# or TLS policy. Unknown URLs fail; no fixture makes a network request.
SH_CURL: Final = """#!/bin/sh
set -eu
[ "$1" = -q ] || exit 90
out=
while [ "$#" -gt 1 ]; do
    case "$1" in
        --output) out=$2; shift ;;
        --header|--proto|--proto-redir|--max-time) shift ;;
        -q|--fail|--silent|--show-error|--location) ;;
        *) exit 91 ;;
    esac
    shift
done
printf '%s\\n' "$1" >> "$FIXTURE/requests"
case "$1" in
    "$FIXTURE_API") [ -z "$out" ]; cat "$FIXTURE/release.json" ;;
    "$FIXTURE_BASE/SHA256SUMS"|"$FIXTURE_BASE/$FIXTURE_ZIP")
        [ -n "$out" ]; cp -- "$FIXTURE/${1##*/}" "$out" ;;
    *) exit 92 ;;
esac
"""

PS_DRIVER: Final = """$ErrorActionPreference = 'Stop'
class FixtureProfile {
    static [bool] GetUserProfileDirectoryW([IntPtr]$token, [Text.StringBuilder]$path, [ref]$size) {
        if ($token -eq [IntPtr]::Zero) { throw 'Installer did not request the current token profile.' }
        $null = $path.Append($env:FIXTURE_PROFILE)
        $size.Value = [uint32]($path.Length + 1)
        return $true
    }
}
class FixtureNotice {
    static [IntPtr] SendMessageTimeout([IntPtr]$hwnd, [UInt32]$msg, [UIntPtr]$wParam, [string]$setting,
        [UInt32]$flags, [UInt32]$timeout, [ref]$result) {
        if ($hwnd -ne [IntPtr]0xffff -or $msg -ne 0x1a -or $setting -cne 'Environment') {
            throw 'Unexpected environment notification.'
        }
        return [IntPtr]1
    }
}
function Add-Type {
    param($AssemblyName, $Namespace, $Name, [switch]$PassThru, $MemberDefinition)
    if ($AssemblyName -ceq 'System.IO.Compression.FileSystem') {
        Microsoft.PowerShell.Utility\\Add-Type -AssemblyName $AssemblyName
    } elseif ($Namespace -ceq 'EvoSpec' -and $Name -ceq 'InstallVolume' -and $PassThru -and $MemberDefinition) {
        Microsoft.PowerShell.Utility\\Add-Type -Namespace $Namespace -Name $Name -MemberDefinition $MemberDefinition -PassThru
    } elseif ($Namespace -ceq 'EvoSpec' -and $Name -ceq 'InstallProfile' -and $PassThru -and $MemberDefinition) {
        [FixtureProfile]
    } elseif ($Namespace -ceq 'EvoSpec' -and $Name -ceq 'EnvironmentNotice' -and $PassThru -and $MemberDefinition) {
        Microsoft.PowerShell.Utility\\Add-Type -Namespace $Namespace -Name $Name -MemberDefinition $MemberDefinition
        [FixtureNotice]
    } else { throw 'Unexpected type load.' }
}
function Get-Item {
    param($LiteralPath, [switch]$Force)
    if ($LiteralPath -ceq 'HKCU:\\Environment') {
        $key = [pscustomobject]@{}
        $key | Add-Member ScriptMethod GetValueNames { 'Path' }
        $key | Add-Member ScriptMethod GetValueKind { 'ExpandString' }
        $key | Add-Member ScriptMethod GetValue {
            if ($args[0] -cne 'Path' -or $args[2] -cne 'DoNotExpandEnvironmentNames') { throw 'Expected raw user PATH.' }
            [IO.File]::ReadAllText("$env:FIXTURE/user-path")
        }
        $key | Add-Member ScriptMethod Close {}
        return $key
    }
    if ($LiteralPath -notmatch '^[A-Z]:[\\\\/]') { throw 'Unexpected provider access.' }
    Microsoft.PowerShell.Management\\Get-Item -LiteralPath $LiteralPath -Force:$Force
}
function Get-Acl {
    param($LiteralPath)
    if ($env:FIXTURE_ACL_ERROR -and $LiteralPath -eq $env:FIXTURE_ACL_ERROR) { throw 'Injected ACL read failure.' }
    if ($env:FIXTURE_ACL_SDDL -and $LiteralPath -eq "$env:FIXTURE_PROFILE\\.evospec-runtime\\versions") {
        # Model the descriptor, not an ownership or permission change on disk.
        $user = [Security.Principal.WindowsIdentity]::GetCurrent().User
        $sddl = $env:FIXTURE_ACL_SDDL.Replace('TOKEN_USER', $user.Value)
        $acl = [Security.AccessControl.DirectorySecurity]::new()
        $acl.SetSecurityDescriptorSddlForm($sddl.Replace('NULL_DACL', 'D:P(A;;FA;;;BA)'))
        if (!$sddl.EndsWith('NULL_DACL')) { return $acl }
        $raw = [pscustomobject]@{ Bytes = $acl.GetSecurityDescriptorBinaryForm() }
        # A zero DACL offset with SE_DACL_PRESENT set models a null DACL.
        foreach ($offset in 16..19) { $raw.Bytes[$offset] = 0 }
        $raw | Add-Member ScriptMethod GetSecurityDescriptorBinaryForm { return ,$this.Bytes }
        return $raw
    }
    if ($LiteralPath -eq $env:FIXTURE_ROOT -or $LiteralPath.StartsWith("$env:FIXTURE_ROOT\\", [StringComparison]::OrdinalIgnoreCase)) {
        return Microsoft.PowerShell.Security\\Get-Acl -LiteralPath $LiteralPath
    }
    # Check real NTFS ACLs inside the fixture, not the developer's profile.
    for ($dir = [IO.DirectoryInfo]::new($env:FIXTURE_ROOT).Parent; $dir; $dir = $dir.Parent) {
        if ($LiteralPath -eq $dir.FullName) {
            return Microsoft.PowerShell.Security\\Get-Acl -LiteralPath $env:FIXTURE_ROOT
        }
    }
    throw 'Unexpected fixture ACL query.'
}
function Set-ItemProperty {
    param($LiteralPath, $Name, $Value, $Type)
    if ($LiteralPath -cne 'HKCU:\\Environment' -or $Name -cne 'Path' -or $Type -cne 'ExpandString') {
        throw 'Unexpected or lossy registry write.'
    }
    [IO.File]::WriteAllText("$env:FIXTURE/user-path", $Value)
}
function curl.exe {
    if ($args[0] -cne '-q') { throw 'Unexpected curl arguments.' }
    $url = $args[-1]
    Add-Content -LiteralPath "$env:FIXTURE/requests" -Value $url
    $global:LASTEXITCODE = 0
    if ($url -ceq $env:FIXTURE_API) {
        Get-Content -Raw -LiteralPath "$env:FIXTURE/release.json"
    } elseif ($url -cin @("$env:FIXTURE_BASE/SHA256SUMS", "$env:FIXTURE_BASE/$env:FIXTURE_ZIP")) {
        $out = [array]::IndexOf($args, '--output')
        if ($out -lt 0) { throw 'Missing fixture output.' }
        $name = $url.Split('/')[-1]
        [IO.File]::Copy("$env:FIXTURE/$name", $args[$out + 1])
    } else {
        throw "Unexpected URL: $url"
    }
}
$pathBefore = $env:Path
if ($env:FIXTURE_REQUESTED_TAG) {
    & $env:FIXTURE_INSTALLER -Version $env:FIXTURE_REQUESTED_TAG
} else {
    & $env:FIXTURE_INSTALLER
}
if (!$?) { exit 1 }
if ($pathBefore -cne $env:Path) { throw 'Installer changed the current shell PATH.' }
exit $LASTEXITCODE
"""

PS_FIXTURE_ACL: Final = r"""$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().User
$other = [Security.Principal.SecurityIdentifier]::new('S-1-5-11')

function New-FixtureDirectory($path, $extra = '') {
    if (!$path.StartsWith("$env:FIXTURE_ROOT\", [StringComparison]::OrdinalIgnoreCase)) { throw 'Not a fixture path.' }
    $private = [Security.AccessControl.DirectorySecurity]::new()
    $sections = [Security.AccessControl.AccessControlSections]::Owner -bor [Security.AccessControl.AccessControlSections]::Access
    $private.SetSecurityDescriptorSddlForm("O:$($user.Value)D:P(A;OICI;FA;;;$($user.Value))(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)$extra", $sections)
    $null = [IO.Directory]::CreateDirectory($path, $private)
    if ((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected fixture path.' }
    [IO.Directory]::SetAccessControl($path, $private)
}
if ($env:FIXTURE_ISOLATE_ROOT -eq '1') {
    $caseRoot = Join-Path $env:FIXTURE_ROOT 'case'
    New-FixtureDirectory $caseRoot
    New-FixtureDirectory (Join-Path $caseRoot 'home')
    if ($env:FIXTURE_ACL_CASE -eq 'isolate-root') { return }
    $env:FIXTURE_ROOT = $caseRoot
}
if ($env:FIXTURE_ACL_CASE -eq 'private-home') {
    New-FixtureDirectory (Join-Path $env:FIXTURE_ROOT 'private-profile')
    return
}
$homePath = $env:USERPROFILE
if (!$homePath.StartsWith("$env:FIXTURE_ROOT\", [StringComparison]::OrdinalIgnoreCase)) { throw 'Not a fixture home.' }
$product = Join-Path $homePath '.evospec-runtime'
$versions = Join-Path $product 'versions'
if ($env:FIXTURE_ACL_CASE -eq 'verify-private') {
    $version = Join-Path $versions $env:FIXTURE_VERIFY_TAG
    foreach ($path in @($product, $versions, $version, (Join-Path $version 'evospec'))) {
        $acl = Get-Acl -LiteralPath $path
        $owners = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
        if ($acl.GetOwner([Security.Principal.SecurityIdentifier]) -ne $user -or !$acl.AreAccessRulesProtected -or
            !$owners.Count -or @($owners | Where-Object {
                $_.IdentityReference.Value -notin @($user.Value, 'S-1-5-18', 'S-1-5-32-544')
            }).Count) {
            throw 'Installed directory was not created with a private ACL and user owner.'
        }
    }
    return
}
if ($env:FIXTURE_ACL_CASE -ne 'snapshot') {
    if ($env:FIXTURE_ACL_CASE -eq 'inherited-write') {
        New-FixtureDirectory $product '(A;CIIO;FW;;;AU)'
        $null = [IO.Directory]::CreateDirectory($versions)
        $acl = Get-Acl -LiteralPath $versions
        if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $user.Value) {
            $acl.SetOwner($user)
            Set-Acl -LiteralPath $versions -AclObject $acl
            $acl = Get-Acl -LiteralPath $versions
        }
        $raw = [Security.AccessControl.RawSecurityDescriptor]::new($acl.GetSecurityDescriptorBinaryForm(), 0)
        if ($raw.Owner.Value -ne $user.Value -or $null -eq $raw.DiscretionaryAcl) {
            throw 'Fixture must have the installing token as owner and a present DACL.'
        }
        if (!($raw.DiscretionaryAcl | Where-Object {
            $_ -is [Security.AccessControl.CommonAce] -and $_.AceType -eq 'AccessAllowed' -and
                $_.SecurityIdentifier.Value -eq $other.Value -and
                ([int]$_.AceFlags -band [int][Security.AccessControl.AceFlags]::Inherited) -and
                !([int]$_.AceFlags -band [int][Security.AccessControl.AceFlags]::InheritOnly) -and
                ($_.AccessMask -band [int][Security.AccessControl.FileSystemRights]::CreateFiles)
        })) { throw 'Fixture lacks an applicable inherited allow ACE granting CreateFiles.' }
    }
    else {
        if ($env:FIXTURE_ACL_CASE -eq 'parent-delete-child') {
            New-FixtureDirectory $homePath '(A;;0x40;;;AU)'
            $acl = Get-Acl -LiteralPath $homePath
            $raw = [Security.AccessControl.RawSecurityDescriptor]::new($acl.GetSecurityDescriptorBinaryForm(), 0)
            $authenticated = @($raw.DiscretionaryAcl | Where-Object {
                $_ -is [Security.AccessControl.CommonAce] -and $_.SecurityIdentifier.Value -eq $other.Value
            })
            if (!($authenticated | Where-Object {
                $_.AceType -eq 'AccessAllowed' -and
                    ($_.AccessMask -band [int][Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles)
            })) {
                throw "Fixture lacks parent deletion rights; Authenticated Users masks: $($authenticated.AccessMask -join ',')."
            }
        } elseif ($env:FIXTURE_ACL_CASE -eq 'non-current-principal-ancestor') {
            New-FixtureDirectory ([IO.DirectoryInfo]::new($homePath).Parent.FullName) '(A;;0x001301BF;;;S-1-5-21-0-0-0-107)'
            New-FixtureDirectory $homePath
        }
        New-FixtureDirectory $product
        New-FixtureDirectory $versions
        if ($env:FIXTURE_ACL_CASE -eq 'parent-delete-child' -and !(Get-Acl -LiteralPath $product).AreAccessRulesProtected) {
            throw 'Fixture leaf is not protected.'
        }
    }
}
foreach ($path in @($homePath, $product, $versions)) { (Get-Acl -LiteralPath $path).Sddl }
"""

PS_EXE: Final = r"""$ErrorActionPreference = 'Stop'
Add-Type -OutputAssembly "$env:FIXTURE/fixture.exe" -OutputType ConsoleApplication -TypeDefinition @'
using System;
using System.IO;
static class FixtureExecutable {
    public static int Main(string[] args) {
        if (args.Length != 1 || args[0] != "--version") return 2;
        var occupied = Environment.GetEnvironmentVariable("FIXTURE_OCCUPY_COMMAND");
        if (occupied != null) {
            using (var file = new FileStream(occupied, FileMode.CreateNew)) {
                var bytes = System.Text.Encoding.ASCII.GetBytes("unrelated user command");
                file.Write(bytes, 0, bytes.Length);
            }
        }
        var marker = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"_internal\.project-version");
        Console.WriteLine(Environment.GetEnvironmentVariable("FIXTURE_REPORT_VERSION") ?? File.ReadAllText(marker).Substring(1));
        return 0;
    }
}
'@
"""

SH_EXE: Final = b"""#!/bin/sh
set -eu
[ "$#" -eq 1 ] && [ "$1" = --version ] || exit 2
exe=$(readlink -f -- "$0")
tag=$(cat "${exe%/*}/_internal/.project-version")
if [ -n "${FIXTURE_OCCUPY_COMMAND:-}" ]; then
    (set -C; printf '%s' 'unrelated user command' > "$FIXTURE_OCCUPY_COMMAND")
fi
printf '%s\\n' "${FIXTURE_REPORT_VERSION:-${tag#v}}"
"""


def private_fixture_home(parent: Path) -> Path:
    """Create a disposable profile without inheriting unrelated host write grants."""
    parent = parent.resolve(strict=True)
    home = parent / "private-profile"
    if os.name == "nt":
        system = Path(os.environ["SYSTEMROOT"])
        powershell = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
        environment = {
            "SYSTEMROOT": str(system), "TEMP": str(parent), "TMP": str(parent),
            "FIXTURE_ROOT": str(parent), "FIXTURE_ACL_CASE": "private-home",
        }
        result = subprocess.run(
            (str(powershell), "-NoProfile", "-NonInteractive", "-Command", PS_FIXTURE_ACL),
            cwd=parent, env=environment, capture_output=True, text=True, errors="replace", timeout=60,
        )
        if result.returncode:
            raise AssertionError(f"Could not create private Windows fixture profile: {result.stderr}")
    else:
        home.mkdir(mode=0o700)
    return home


@final
class RemoteInstallerTests(unittest.TestCase):
    _windows_executable: ClassVar[bytes | None] = None

    def __init__(self, methodName: str = "runTest") -> None:
        super().__init__(methodName)
        system = platform.system()
        self.windows = system == "Windows"
        self.platform = f"{system.lower()}-x86_64"
        self.suffix = ".exe" if self.windows else ""
        self.root = self.home = self.versions = self.fixture = self.bin = self.consumer = self.user_command = self.driver = Path()

    def setUp(self) -> None:
        if self.platform not in ("windows-x86_64", "linux-x86_64") or platform.machine().lower() not in ("amd64", "x86_64"):
            self.skipTest("installer fixtures require Windows or Linux x86_64")

    def _prepare_fixture(self, acl_case: str = "isolate-root", home: str = "home") -> bytes:
        workspace = Path(self.enterContext(TemporaryDirectory[str](prefix="evospec remote installer "))).resolve()
        self.root = workspace / "case" if self.windows else workspace
        self.home = self.root / home
        acl_before = b""
        if self.windows:
            setup = workspace / "fixture-acl.ps1"
            _ = setup.write_text(PS_FIXTURE_ACL, encoding="ascii")
            try:
                result = subprocess.run(
                    (*self._powershell(), "-File", str(setup)), cwd=workspace,
                    env={"FIXTURE_ROOT": str(workspace), "FIXTURE_ISOLATE_ROOT": "1", "FIXTURE_ACL_CASE": acl_case,
                         "USERPROFILE": str(self.home), "TEMP": str(workspace), "TMP": str(workspace),
                         "SYSTEMROOT": os.environ["SYSTEMROOT"]},
                    capture_output=True, timeout=60,
                )
            except subprocess.TimeoutExpired as error:
                self.fail(f"Fixture setup: PowerShell ACL preparation timed out before installation: {error.stderr!r}")
            self.assertEqual(result.returncode, 0, f"Fixture setup: PowerShell ACL preparation: {result.stderr.decode(errors='replace')}")
            acl_before = result.stdout
            # PowerShell can write its module cache in the consumer cwd if profile Local is missing.
            (self.home / "AppData/Local").mkdir(parents=True, exist_ok=True)
        base_home = self.root / "home"
        base_home.mkdir(exist_ok=self.windows)
        self.versions = self.home / (".evospec-runtime/versions" if self.windows else ".local/share/evospec/versions")
        self.fixture = self.root / "acquisition"
        self.fixture.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.consumer = self.root / "consumer"
        self.consumer.mkdir()
        self.user_command = self.bin / f"evospec{self.suffix}"
        if self.windows:
            (base_home / "prior commands").mkdir()
            _ = (self.fixture / "user-path").write_text(r"%FIXTURE_PRIOR%;%SYSTEMROOT%\System32", encoding="ascii")
            self.driver = self.root / "driver.ps1"
            _ = self.driver.write_text(PS_DRIVER, encoding="ascii")
        else:
            fetch = self.bin / "curl"
            _ = fetch.write_text(SH_CURL, encoding="ascii", newline="\n")
            fetch.chmod(0o700)
        return acl_before

    def _zip_name(self, tag: str) -> str:
        return f"evospec-{tag[1:]}-{self.platform}.zip"

    @staticmethod
    def _payload_names(tag: str) -> tuple[str, ...]:
        return (
            f"evospec-{tag[1:]}-linux-x86_64.zip", f"evospec-{tag[1:]}-windows-x86_64.zip",
            "install-evospec.ps1", "install-evospec.sh",
        )

    def _release(self, tag: str, issue: str = "") -> None:
        base = f"https://github.com/{REPO}/releases/download/{tag}"
        assets = [
            {"name": asset, "browser_download_url": f"{base}/{asset}", "state": "uploaded"}
            for asset in (*self._payload_names(tag), "SHA256SUMS")
        ]
        if issue == "missing asset":
            _ = assets.pop()
        elif issue == "duplicate asset":
            assets.append(assets[0])
        elif issue == "unexpected URL":
            assets[0]["browser_download_url"] = f"{base}/another.zip"
        release = {
            "tag_name": tag, "draft": issue == "draft", "prerelease": issue == "prerelease", "assets": assets,
        }
        _ = (self.fixture / "release.json").write_text(json.dumps(release), encoding="ascii")

    def _archive(self, tag: str, issue: str = "", *, executable: bytes = b"native launcher") -> Path:
        name = self._zip_name(tag)
        archive = self.fixture / name
        entries = [
            *((f"evospec/{name}{self.suffix}", executable if name == "evospec" else b"native launcher", 0o100755)
              for name in LAUNCHERS
              if not (issue == "missing launcher" and name == LAUNCHERS[-1])),
            ("evospec/_internal/LICENSE", b"MIT\n", 0o100644),
            ("evospec/_internal/.project-version", (tag if issue != "wrong marker" else "v9.9.9").encode("ascii"), 0o100644),
            *((f"evospec/_internal/{name}", b"fixture bundled installer", 0o100644)
              for name in ("install-evospec.ps1", "install-evospec.sh")
              if not (issue == "missing bundled installer" and name.endswith(".sh"))),
            ("evospec/_internal/Docs/fixture.txt", b"fixture runtime data", 0o100644),
        ]
        if issue in (
            "../escape", "evospec/_internal/../escape", "extra", "evospec/_internal/Docs/fixture.txt",
            "evospec/_internal/docs/other", "evospec/_internal/Docs/fixture.txt/other",
            "evospec/_internal/CON.txt", "evospec/_internal/unsafe ",
        ):
            entries.append((issue, b"unsafe", 0o100644))
        if issue == "symlink member":
            entries.append(("evospec/_internal/link", b"../../escape", 0o120777))
        with warnings.catch_warnings(), zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as payload:
            warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
            for member, data, mode in entries:
                info = zipfile.ZipInfo(member)
                info.create_system = 3
                info.external_attr = mode << 16
                payload.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
        self._checksums(archive)
        return archive

    def _checksums(self, archive: Path, issue: str = "") -> None:
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if issue == "mismatch":
            digest = "0" * 64
        record = f"{digest}  {archive.name}\n"
        candidate = {
            "missing": "",
            "duplicate": record * 2,
            "malformed": f"{digest[:63]}  {archive.name}\n",
        }.get(issue, record)
        tag = "v" + archive.name.removeprefix("evospec-").split("-", 1)[0]
        other_names = [name for name in self._payload_names(tag) if name != archive.name]
        if issue == "missing other declaration":
            _ = other_names.pop()
        candidate += "".join(f"{'1' * 64}  {name}\n" for name in other_names)
        _ = (self.fixture / "SHA256SUMS").write_text(candidate, encoding="ascii", newline="\n")

    def _environment(self) -> dict[str, str]:
        # Only fixture and system command directories; never inherit a developer's commands.
        environment = {k: os.environ[k] for k in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC") if k in os.environ}
        system_path = str(Path(environment["SYSTEMROOT"]) / "System32") if self.windows else "/usr/bin:/bin"
        environment.update(
            HOME=str(self.home), USERPROFILE=str(self.home), LOCALAPPDATA=str(self.root / "legacy local data"),
            FIXTURE_PROFILE=str(self.home), TMPDIR=str(self.root),
            TEMP=str(self.root), TMP=str(self.root), PATH=f"{self.bin}{os.pathsep}{system_path}",
            PATHEXT=".COM;.EXE;.BAT;.CMD", FIXTURE=str(self.fixture), FIXTURE_PRIOR=str(self.home / "prior commands"),
            FIXTURE_ROOT=str(self.root),
        )
        return environment

    @staticmethod
    def _powershell() -> tuple[str, ...]:
        path = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        return (str(path), "-NoProfile", "-NonInteractive")

    def _run(
        self, tag: str, requested: str | None = None, *, acl_error: Path | None = None, acl_sddl: str = "",
        reported_version: str | None = None, occupied_command: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        route = "latest" if requested is None else f"tags/{requested}"
        environment = self._environment()
        environment.update(
            FIXTURE_API=f"https://api.github.com/repos/{REPO}/releases/{route}",
            FIXTURE_BASE=f"https://github.com/{REPO}/releases/download/{tag}", FIXTURE_ZIP=self._zip_name(tag),
        )
        if reported_version is not None:
            environment["FIXTURE_REPORT_VERSION"] = reported_version
        if occupied_command is not None:
            environment["FIXTURE_OCCUPY_COMMAND"] = str(occupied_command)
        if self.windows:
            environment["FIXTURE_INSTALLER"] = str(ROOT / "scripts/install-evospec.ps1")
            if acl_error is not None:
                environment["FIXTURE_ACL_ERROR"] = str(acl_error)
            if acl_sddl:
                environment["FIXTURE_ACL_SDDL"] = acl_sddl
            if requested is not None:
                environment["FIXTURE_REQUESTED_TAG"] = requested
            command = (*self._powershell(), "-File", str(self.driver))
        else:
            command = ("sh", str(ROOT / "scripts/install-evospec.sh"), *((requested,) if requested is not None else ()))
        return subprocess.run(
            command, cwd=self.consumer, env=environment, capture_output=True, text=True, errors="replace", timeout=120,
        )

    def _windows_fixture_acl(self, case: str, tag: str = "") -> bytes:
        self.assertTrue(self.windows)
        environment = self._environment()
        environment.update(FIXTURE_ACL_CASE=case, FIXTURE_VERIFY_TAG=tag)
        result = subprocess.run(
            (*self._powershell(), "-Command", PS_FIXTURE_ACL), cwd=self.consumer, env=environment,
            capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return result.stdout

    def _fixture_executable(self) -> bytes:
        if not self.windows:
            return SH_EXE
        cls = type(self)
        executable = cls._windows_executable
        if executable is None:
            _ = subprocess.run(
                (*self._powershell(), "-Command", PS_EXE), cwd=self.consumer, env=self._environment(),
                capture_output=True, check=True, timeout=30,
            )
            # Only the compiled bytes are shared; archives and installed copies remain case-local.
            executable = cls._windows_executable = (self.fixture / "fixture.exe").read_bytes()
        return executable

    def _assert_short_version(self, tag: str, *, native_doctor: bool = False) -> None:
        environment = self._environment()
        exe = self.versions / tag / "evospec" / f"evospec{self.suffix}"
        environment["FIXTURE_EXPECTED_EXE"] = str(exe)
        if self.windows:
            # Model a fresh desktop shell importing the saved user PATH. Actual
            # resolution and process launch happen in Windows PowerShell.
            saved = (self.fixture / "user-path").read_text(encoding="ascii")
            stable = self.home / ".evospec-runtime/bin/evospec.cmd"
            self.assertEqual(saved, rf"%FIXTURE_PRIOR%;%SYSTEMROOT%\System32;{stable.parent}")
            saved = saved.replace("%FIXTURE_PRIOR%", environment["FIXTURE_PRIOR"]).replace("%SYSTEMROOT%", environment["SYSTEMROOT"])
            environment["PATH"] += f";{saved}"
            environment["FIXTURE_EXPECTED_COMMAND"] = str(stable)
            command = (
                *self._powershell(), "-Command",
                "$ErrorActionPreference='Stop'; if ((Get-Command evospec).Path -ne $env:FIXTURE_EXPECTED_COMMAND) { exit 8 }; "
                "evospec --version; exit $LASTEXITCODE",
            )
        else:
            link = self.home / ".local/bin/evospec"
            reference = self.home / ".local/share/evospec/current"
            self.assertEqual(link.readlink(), reference / "evospec")
            self.assertEqual(reference.readlink(), exe.parent)
            environment["PATH"] += f":{link.parent}"
            environment["FIXTURE_EXPECTED_LINK"] = str(link)
            command = ("sh", "-ec", 'p=$(command -v evospec); [ "$p" = "$FIXTURE_EXPECTED_LINK" ]; '
                        '[ "$(readlink -f -- "$p")" = "$FIXTURE_EXPECTED_EXE" ]; exec evospec --version')
        version = subprocess.run(command, cwd=self.consumer, env=environment, capture_output=True, timeout=30)
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertEqual(version.stdout.decode("ascii").splitlines(), [tag[1:]])
        if native_doctor:
            doctor_command = (*command[:-1], "evospec doctor; exit $LASTEXITCODE") if self.windows else ("sh", "-ec", "evospec doctor")
            doctor = subprocess.run(doctor_command, cwd=self.consumer, env=environment, capture_output=True, timeout=30)
            self.assertEqual(doctor.returncode, 0, doctor.stderr)
            self.assertIn(f"Installed runtime: READY ({tag})".encode(), doctor.stdout)
            self.assertEqual(doctor.stdout.count(b"Native entrypoint:"), 3)

    def _assert_refused(self, result: subprocess.CompletedProcess[str], reason: str) -> None:
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(reason, result.stderr)
        self.assertEqual(list(self.consumer.iterdir()), [])
        self.assertEqual(list(self.versions.glob(".stage-*")), [])

    def test_latest_and_explicit_version_preserve_prior_runtime_and_commands(self) -> None:
        _ = self._prepare_fixture()
        first = f"v{source_version(ROOT)}"
        newer = "v0.10.0"
        executable = self._fixture_executable()
        legacy = self.root / "legacy local data/EvoSpec/sentinel"
        if self.windows:
            legacy.parent.mkdir(parents=True)
            _ = legacy.write_bytes(b"legacy runtime data")
        for tag, requested in ((first, None), (newer, newer)):
            self._release(tag)
            _ = self._archive(tag, executable=executable)
            result = self._run(tag, requested)
            self.assertEqual(result.returncode, 0, result.stderr)
            bundle = self.versions / tag / "evospec"
            self.assertIn(f"Installed EvoSpec {tag} in {bundle}", result.stdout)
            self.assertIn("Full-path fallback", result.stdout)
            if requested is None:
                self.assertIn("new shell" if self.windows else "new login shell", result.stdout)
                if self.windows:
                    _ = self._windows_fixture_acl("verify-private", tag)
            self._assert_short_version(tag)
            self.assertEqual((bundle / "_internal/.project-version").read_bytes(), tag.encode("ascii"))
            self.assertEqual((bundle / "_internal/Docs/fixture.txt").read_bytes(), b"fixture runtime data")
            for name in LAUNCHERS:
                launcher = bundle / f"{name}{self.suffix}"
                self.assertEqual(launcher.read_bytes(), executable if name == "evospec" else b"native launcher")
                if not self.windows:
                    self.assertEqual(launcher.stat().st_mode & 0o777, 0o755)

        prior = self.versions / first / "evospec/_internal/Docs/fixture.txt"
        self.assertEqual(prior.read_bytes(), b"fixture runtime data")
        same = self._run(newer, newer)
        self.assertEqual(same.returncode, 0, same.stderr)
        self.assertIn("already current", same.stdout)
        self._release(first)
        self._assert_refused(self._run(first), "Refusing to downgrade")
        self.assertEqual(prior.read_bytes(), b"fixture runtime data")
        self._assert_short_version(newer)
        requests = (self.fixture / "requests").read_text(encoding="ascii").splitlines()
        api = f"https://api.github.com/repos/{REPO}/releases/"
        self.assertEqual([url for url in requests if url.startswith(api)],
                         [api + "latest", api + f"tags/{newer}", api + f"tags/{newer}", api + "latest"])
        self.assertEqual(sum(url.endswith("/SHA256SUMS") for url in requests), 2)
        if self.windows:
            self.assertEqual(legacy.read_bytes(), b"legacy runtime data")

    def test_bad_new_runtime_preserves_the_working_command(self) -> None:
        _ = self._prepare_fixture()
        prior = "v1.2.3"
        self._release(prior)
        executable = self._fixture_executable()
        _ = self._archive(prior, executable=executable)
        installed = self._run(prior)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        newer = "v1.3.0"
        self._release(newer)
        candidate = self._archive(newer, executable=executable)
        self._checksums(candidate, "mismatch")
        self._assert_refused(self._run(newer), "SHA-256 mismatch")
        self._checksums(candidate)
        self._assert_refused(self._run(newer, reported_version=prior[1:]), "Native archive executable did not report")
        self._assert_short_version(prior)
        self.assertFalse((self.versions / newer).exists())

    @unittest.skipUnless(platform.system() == "Windows", "Windows file sharing activation guard")
    def test_failed_private_activation_retries_exact_candidate_without_replacing_launcher(self) -> None:
        _ = self._prepare_fixture()
        prior, newer = "v1.2.3", "v1.3.0"
        executable = self._fixture_executable()
        self._release(prior)
        _ = self._archive(prior, executable=executable)
        first = self._run(prior)
        self.assertEqual(first.returncode, 0, first.stderr)
        product = self.versions.parent
        launcher, current = product / "bin/evospec.cmd", product / "current.cmd"
        launcher_before, current_before = launcher.read_bytes(), current.read_bytes()
        launcher_id = launcher.stat().st_ino
        self._release(newer)
        _ = self._archive(newer, executable=executable)
        with current.open("rb"):
            self._assert_refused(self._run(newer), "Could not atomically switch the active runtime")
            self.assertEqual(current.read_bytes(), current_before)
            self.assertEqual(launcher.read_bytes(), launcher_before)
            self._assert_short_version(prior)
        candidate = self.versions / newer
        self.assertTrue(candidate.is_dir())
        candidate_id = candidate.stat().st_ino
        retained = candidate / "evospec/_internal/Docs/fixture.txt"
        retained.write_bytes(b"unrelated edit")
        self._assert_refused(self._run(newer), "does not match the verified candidate")
        self.assertEqual(retained.read_bytes(), b"unrelated edit")
        retained.write_bytes(b"fixture runtime data")
        with launcher.open("rb"):
            result = self._run(newer)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(candidate.stat().st_ino, candidate_id)
        self.assertEqual(launcher.stat().st_ino, launcher_id)
        self.assertEqual(launcher.read_bytes(), launcher_before)
        self._assert_short_version(newer)

    def test_leaves_unrelated_short_command_in_place(self) -> None:
        _ = self._prepare_fixture()
        _ = self.user_command.write_bytes(b"user command\n")
        self.user_command.chmod(0o700)
        self._release(TEST_TAG)
        _ = self._archive(TEST_TAG)
        result = self._run(TEST_TAG)
        self._assert_refused(result, "another evospec command")
        self.assertEqual(self.user_command.read_bytes(), b"user command\n")
        self.assertFalse((self.home / ".local/bin/evospec").exists())
        if self.windows:
            self.assertEqual((self.fixture / "user-path").read_text(encoding="ascii"), r"%FIXTURE_PRIOR%;%SYSTEMROOT%\System32")
        self.assertFalse((self.versions / TEST_TAG).exists())

    def test_first_activation_preserves_public_command_created_during_validation(self) -> None:
        _ = self._prepare_fixture()
        self._release(TEST_TAG)
        _ = self._archive(TEST_TAG, executable=self._fixture_executable())
        launcher = (
            self.versions.parent / "bin/evospec.cmd" if self.windows else self.home / ".local/bin/evospec"
        )
        result = self._run(TEST_TAG, occupied_command=launcher)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("foreign evospec command" if self.windows else "stable command is already occupied", result.stderr)
        self.assertEqual(launcher.read_bytes(), b"unrelated user command")
        self.assertFalse((self.versions / TEST_TAG).exists())

    def test_refuses_missing_ambiguous_or_untrusted_release_assets(self) -> None:
        _ = self._prepare_fixture()
        for issue, reason in (
            ("missing asset", "release asset"), ("duplicate asset", "release asset"), ("unexpected URL", "release asset"),
            ("draft", "published stable"), ("prerelease", "published stable"),
        ):
            with self.subTest(issue=issue):
                self._release(TEST_TAG, issue)
                self._assert_refused(self._run(TEST_TAG), reason)
                self.assertFalse(self.versions.exists())
        self._assert_refused(self._run(TEST_TAG, "v1.2.3-rc.1"), "stable version")

    def test_refuses_missing_ambiguous_malformed_or_mismatched_checksum(self) -> None:
        _ = self._prepare_fixture()
        self._release(TEST_TAG)
        archive = self._archive(TEST_TAG)
        for issue in ("missing", "duplicate", "malformed", "missing other declaration", "mismatch"):
            with self.subTest(issue=issue):
                self._checksums(archive, issue)
                reason = "SHA-256 mismatch" if issue == "mismatch" else "SHA256SUMS"
                self._assert_refused(self._run(TEST_TAG), reason)
                self.assertFalse((self.versions / TEST_TAG).exists())

    def test_refuses_unsafe_or_conflicting_archive_without_installing(self) -> None:
        _ = self._prepare_fixture()
        self._release(TEST_TAG)
        for issue in (
            "../escape", "evospec/_internal/../escape", "extra", "symlink member", "missing launcher", "wrong marker",
            "missing bundled installer",
            "evospec/_internal/Docs/fixture.txt", "evospec/_internal/docs/other", "evospec/_internal/Docs/fixture.txt/other",
            "evospec/_internal/CON.txt", "evospec/_internal/unsafe ",
        ):
            with self.subTest(issue=issue):
                _ = self._archive(TEST_TAG, issue)
                self._assert_refused(self._run(TEST_TAG), "archive")
                self.assertEqual(list(self.versions.iterdir()), [])

    def test_preserves_unrelated_destination(self) -> None:
        _ = self._prepare_fixture("safe")
        self._release(TEST_TAG)
        if not self.windows:
            self.versions.mkdir(parents=True)
        destination = self.versions / TEST_TAG
        _ = destination.write_bytes(b"unrelated\n")
        self._assert_refused(self._run(TEST_TAG), "Refusing to overwrite")
        self.assertEqual(destination.read_bytes(), b"unrelated\n")

    def _assert_windows_location_refusal(
        self, before: bytes, path: Path, reason: str, *, inject: bool = False, guidance: str = "",
    ) -> None:
        sentinel = self.versions / "unrelated.txt"
        _ = sentinel.write_bytes(b"unchanged\n")
        self._release(TEST_TAG)
        _ = self._archive(TEST_TAG)
        result = self._run(TEST_TAG, acl_error=path if inject else None)
        self._assert_refused(result, reason)
        self.assertEqual(result.stderr.splitlines()[0], f"EvoSpec install: {reason}")
        if guidance:
            self.assertIn(guidance, result.stderr)
        self.assertNotIn("Installed EvoSpec", result.stdout)
        self.assertFalse((self.versions / TEST_TAG).exists())
        self.assertEqual(sentinel.read_bytes(), b"unchanged\n")
        self.assertTrue(before == self._windows_fixture_acl("snapshot"), "fixture ACL changed")
        self.assertEqual((self.fixture / "user-path").read_text(encoding="ascii"), r"%FIXTURE_PRIOR%;%SYSTEMROOT%\System32")
        self.assertEqual((self.fixture / "requests").read_text(encoding="ascii").splitlines(),
                         [f"https://api.github.com/repos/{REPO}/releases/latest"])

    @unittest.skipUnless(platform.system() == "Windows", "isolated NTFS ACL fixture")
    def test_windows_rejects_inherited_write_on_versions(self) -> None:
        before = self._prepare_fixture("inherited-write")
        self._assert_windows_location_refusal(
            before, self.versions, "Unsafe install directory ACL: write grant to an untrusted principal.",
        )

    @unittest.skipUnless(platform.system() == "Windows", "isolated NTFS ACL fixture")
    def test_windows_rejects_parent_replacement_rights_despite_protected_leaf(self) -> None:
        before = self._prepare_fixture("parent-delete-child", "home/replacement test parent")
        self._assert_windows_location_refusal(
            before, self.home, "Unsafe install directory ACL: write grant to an untrusted principal.",
        )

    @unittest.skipUnless(platform.system() == "Windows", "isolated NTFS ACL fixture")
    def test_windows_rejects_non_current_principal_ancestor_with_manual_guidance(self) -> None:
        before = self._prepare_fixture("non-current-principal-ancestor", "home/AppData/Local")
        self._assert_windows_location_refusal(
            before, self.home.parent, "Unsafe install directory ACL: write grant to an untrusted principal.",
            guidance="Verify the ZIP against SHA256SUMS, inspect it, and extract it into a new trusted local directory you own",
        )

    @unittest.skipUnless(platform.system() == "Windows", "isolated NTFS ACL fixture")
    def test_windows_rejects_indeterminate_acl(self) -> None:
        before = self._prepare_fixture("safe")
        self._assert_windows_location_refusal(before, self.versions, "Could not verify install directory ACL.", inject=True)

    @unittest.skipUnless(platform.system() == "Windows", "modeled descriptors in isolated Windows installer")
    def test_windows_private_owner_matrix(self) -> None:
        before = self._prepare_fixture("safe")
        self._release(TEST_TAG)
        _ = self._archive(TEST_TAG, executable=self._fixture_executable())
        safe = "D:P(A;;FA;;;SY)(A;;FA;;;BA)"
        owner_mismatch = "Unsafe install directory ownership: owner mismatch."
        for descriptor, reason in (
            (f"O:SY{safe}", owner_mismatch),
            (f"O:S-1-5-21-0-0-0-107{safe}", owner_mismatch),
            ("O:BANULL_DACL", "Unsafe install directory ACL: null DACL."),
            (f"O:BA{safe}(A;;FW;;;AU)", "Unsafe install directory ACL: write grant to an untrusted principal."),
        ):
            with self.subTest(reason=reason, descriptor=descriptor):
                result = self._run(TEST_TAG, acl_sddl=descriptor)
                self._assert_refused(result, reason)
                self.assertEqual(result.stderr.splitlines()[0], f"EvoSpec install: {reason}")
                self.assertFalse((self.versions / TEST_TAG).exists())
        for owner in ("BA", "TOKEN_USER"):
            with self.subTest(owner=owner):
                result = self._run(TEST_TAG, acl_sddl=f"O:{owner}{safe}")
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._windows_fixture_acl("snapshot"), before)

    @unittest.skipUnless(platform.system() == "Linux", "POSIX host and symbolic-link fixtures")
    def test_posix_unsupported_platform_and_linked_install_root(self) -> None:
        _ = self._prepare_fixture()
        uname = self.bin / "uname"
        _ = uname.write_text('#!/bin/sh\n[ "$1" = -s ] && echo Linux || echo aarch64\n', encoding="ascii")
        uname.chmod(0o700)
        self._assert_refused(self._run(TEST_TAG), "Supported platform: Linux x86_64")
        self.assertFalse((self.fixture / "requests").exists())
        uname.unlink()
        (self.home / ".local").symlink_to(self.consumer, target_is_directory=True)
        self._release(TEST_TAG)
        self._assert_refused(self._run(TEST_TAG), "Unsafe install directory")
        self.assertTrue((self.home / ".local").is_symlink())

    def test_installs_and_runs_exact_native_archive(self) -> None:
        source = os.environ.get("EVOSPEC_TEST_NATIVE_ARCHIVE_DIR")
        if source is None:
            self.skipTest("requires this platform's locally built candidate archive")
        _ = self._prepare_fixture()
        tag = f"v{source_version(ROOT)}"
        name = self._zip_name(tag)
        archive = self.fixture / name
        _ = shutil.copyfile(Path(source) / name, archive)
        self._release(tag)
        self._checksums(archive)
        result = self._run(tag, tag)
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_short_version(tag, native_doctor=True)
        self.assertEqual(list(self.consumer.iterdir()), [])
