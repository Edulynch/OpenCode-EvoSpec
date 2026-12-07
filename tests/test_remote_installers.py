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
from typing import Final, final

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
    $private = [Security.AccessControl.DirectorySecurity]::new()
    $private.SetSecurityDescriptorSddlForm("O:$($user.Value)D:P(A;OICI;FA;;;$($user.Value))(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)$extra")
    $null = [IO.Directory]::CreateDirectory($path, $private)
}
if ($env:FIXTURE_ACL_CASE -eq 'isolate-root') {
    New-FixtureDirectory (Join-Path $env:FIXTURE_ROOT 'case')
    return
}
$homePath = $env:LOCALAPPDATA
if (!$homePath.StartsWith("$env:FIXTURE_ROOT\", [StringComparison]::OrdinalIgnoreCase)) { throw 'Not a fixture home.' }
$product = Join-Path $homePath 'EvoSpec'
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
        $rules = (Get-Acl -LiteralPath $versions).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
        if (!($rules | Where-Object {
            $_.IsInherited -and $_.IdentityReference.Value -eq $other.Value -and
                ([int]$_.FileSystemRights -band [int][Security.AccessControl.FileSystemRights]::CreateFiles)
        })) { throw 'Fixture lacks effective inherited write.' }
    }
    else {
        if ($env:FIXTURE_ACL_CASE -eq 'parent-delete-child') {
            New-FixtureDirectory $homePath '(A;;0x40;;;AU)'
            $rules = (Get-Acl -LiteralPath $homePath).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
            if (!($rules | Where-Object {
                $_.IdentityReference.Value -eq $other.Value -and
                    ([int]$_.FileSystemRights -band [int][Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles)
            })) { throw 'Fixture lacks parent deletion rights.' }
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
        var marker = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"_internal\.project-version");
        Console.WriteLine(File.ReadAllText(marker).Substring(1));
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
printf '%s\\n' "${tag#v}"
"""


@final
class RemoteInstallerTests(unittest.TestCase):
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
        self.root = Path(self.enterContext(TemporaryDirectory[str](prefix="evospec remote installer "))).resolve()
        if self.windows:
            result = subprocess.run(
                (*self._powershell(), "-Command", PS_FIXTURE_ACL), cwd=self.root,
                env={"FIXTURE_ROOT": str(self.root), "FIXTURE_ACL_CASE": "isolate-root", "TEMP": str(self.root),
                     "TMP": str(self.root), "SYSTEMROOT": os.environ["SYSTEMROOT"]},
                capture_output=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.root /= "case"
        self.home = self.root / "home"
        self.home.mkdir()
        self.versions = self.home / ("EvoSpec/versions" if self.windows else ".local/share/evospec/versions")
        self.fixture = self.root / "acquisition"
        self.fixture.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.consumer = self.root / "consumer"
        self.consumer.mkdir()
        self.user_command = self.bin / f"evospec{self.suffix}"
        if self.windows:
            (self.home / "prior commands").mkdir()
            _ = (self.fixture / "user-path").write_text(r"%FIXTURE_PRIOR%;%SYSTEMROOT%\System32", encoding="ascii")
            self.driver = self.root / "driver.ps1"
            _ = self.driver.write_text(PS_DRIVER, encoding="ascii")
        else:
            fetch = self.bin / "curl"
            _ = fetch.write_text(SH_CURL, encoding="ascii", newline="\n")
            fetch.chmod(0o700)

    def _zip_name(self, tag: str) -> str:
        return f"evospec-{tag[1:]}-{self.platform}.zip"

    def _release(self, tag: str, issue: str = "") -> None:
        name = self._zip_name(tag)
        base = f"https://github.com/{REPO}/releases/download/{tag}"
        assets = [
            {"name": asset, "browser_download_url": f"{base}/{asset}", "state": "uploaded"}
            for asset in (name, "SHA256SUMS")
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
        _ = (self.fixture / "SHA256SUMS").write_text(candidate, encoding="ascii", newline="\n")

    def _environment(self) -> dict[str, str]:
        # Only fixture and system command directories; never inherit a developer's commands.
        environment = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC") if k in os.environ}
        system_path = str(Path(environment["SYSTEMROOT"]) / "System32") if self.windows else "/usr/bin:/bin"
        environment.update(
            HOME=str(self.home), LOCALAPPDATA=str(self.home), TMPDIR=str(self.root),
            TEMP=str(self.root), TMP=str(self.root), PATH=f"{self.bin}{os.pathsep}{system_path}",
            PATHEXT=".COM;.EXE;.BAT;.CMD", FIXTURE=str(self.fixture), FIXTURE_PRIOR=str(self.home / "prior commands"),
            FIXTURE_ROOT=str(self.root),
        )
        return environment

    @staticmethod
    def _powershell() -> tuple[str, ...]:
        path = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        return (str(path), "-NoProfile", "-NonInteractive")

    def _run(self, tag: str, requested: str | None = None, *, acl_error: Path | None = None) -> subprocess.CompletedProcess[str]:
        route = "latest" if requested is None else f"tags/{requested}"
        environment = self._environment()
        environment.update(
            FIXTURE_API=f"https://api.github.com/repos/{REPO}/releases/{route}",
            FIXTURE_BASE=f"https://github.com/{REPO}/releases/download/{tag}", FIXTURE_ZIP=self._zip_name(tag),
        )
        if self.windows:
            environment["FIXTURE_INSTALLER"] = str(ROOT / "scripts/install-evospec.ps1")
            if acl_error is not None:
                environment["FIXTURE_ACL_ERROR"] = str(acl_error)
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
        _ = subprocess.run(
            (*self._powershell(), "-Command", PS_EXE), cwd=self.consumer, env=self._environment(),
            capture_output=True, check=True, timeout=30,
        )
        return (self.fixture / "fixture.exe").read_bytes()

    def _assert_short_version(self, tag: str) -> None:
        environment = self._environment()
        exe = self.versions / tag / "evospec" / f"evospec{self.suffix}"
        environment["FIXTURE_EXPECTED_EXE"] = str(exe)
        if self.windows:
            # Model a fresh desktop shell importing the saved user PATH. Actual
            # resolution and process launch happen in Windows PowerShell.
            saved = (self.fixture / "user-path").read_text(encoding="ascii")
            self.assertEqual(saved, rf"%FIXTURE_PRIOR%;%SYSTEMROOT%\System32;{exe.parent}")
            saved = saved.replace("%FIXTURE_PRIOR%", environment["FIXTURE_PRIOR"]).replace("%SYSTEMROOT%", environment["SYSTEMROOT"])
            environment["PATH"] += f";{saved}"
            command = (
                *self._powershell(), "-Command",
                "$ErrorActionPreference='Stop'; if ((Get-Command evospec).Path -ne $env:FIXTURE_EXPECTED_EXE) { exit 8 }; "
                "evospec --version; exit $LASTEXITCODE",
            )
        else:
            link = self.home / ".local/bin/evospec"
            self.assertEqual(link.readlink(), exe)
            environment["PATH"] += f":{link.parent}"
            environment["FIXTURE_EXPECTED_LINK"] = str(link)
            command = ("sh", "-ec", 'p=$(command -v evospec); [ "$p" = "$FIXTURE_EXPECTED_LINK" ]; '
                       '[ "$(readlink -- "$p")" = "$FIXTURE_EXPECTED_EXE" ]; exec evospec --version')
        version = subprocess.run(command, cwd=self.consumer, env=environment, capture_output=True, timeout=30)
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertEqual(version.stdout.decode("ascii").splitlines(), [tag[1:]])

    def _assert_refused(self, result: subprocess.CompletedProcess[str], reason: str) -> None:
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(reason, result.stderr)
        self.assertEqual(list(self.consumer.iterdir()), [])
        self.assertEqual(list(self.versions.glob(".stage-*")), [])

    def test_latest_and_explicit_version_preserve_prior_runtime_and_commands(self) -> None:
        first = f"v{source_version(ROOT)}"
        executable = self._fixture_executable()
        for tag, requested in ((first, None), ("v1.2.4", "v1.2.4")):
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
                self._assert_short_version(first)
            else:
                self.assertIn("another evospec command" if self.windows else "left unchanged", result.stdout)
            self.assertEqual((bundle / "_internal/.project-version").read_bytes(), tag.encode("ascii"))
            self.assertEqual((bundle / "_internal/Docs/fixture.txt").read_bytes(), b"fixture runtime data")
            for name in LAUNCHERS:
                launcher = bundle / f"{name}{self.suffix}"
                self.assertEqual(launcher.read_bytes(), executable if name == "evospec" else b"native launcher")
                if not self.windows:
                    self.assertEqual(launcher.stat().st_mode & 0o777, 0o755)

        prior = self.versions / first / "evospec/_internal/Docs/fixture.txt"
        self.assertEqual(prior.read_bytes(), b"fixture runtime data")
        self._assert_refused(self._run("v1.2.4", "v1.2.4"), "Refusing to overwrite")
        self.assertEqual(prior.read_bytes(), b"fixture runtime data")
        self._assert_short_version(first)
        requests = (self.fixture / "requests").read_text(encoding="ascii").splitlines()
        api = f"https://api.github.com/repos/{REPO}/releases/"
        self.assertEqual([url for url in requests if url.startswith(api)], [api + "latest", api + "tags/v1.2.4", api + "tags/v1.2.4"])

    def test_leaves_unrelated_short_command_in_place(self) -> None:
        _ = self.user_command.write_bytes(b"user command\n")
        self.user_command.chmod(0o700)
        self._release(TEST_TAG)
        _ = self._archive(TEST_TAG)
        result = self._run(TEST_TAG)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("another evospec command" if self.windows else "left unchanged", result.stdout)
        self.assertIn("Full-path fallback", result.stdout)
        self.assertEqual(self.user_command.read_bytes(), b"user command\n")
        self.assertFalse((self.home / ".local/bin/evospec").exists())
        if self.windows:
            self.assertEqual((self.fixture / "user-path").read_text(encoding="ascii"), r"%FIXTURE_PRIOR%;%SYSTEMROOT%\System32")
        self.assertTrue((self.versions / TEST_TAG / "evospec" / f"evospec{self.suffix}").is_file())

    def test_refuses_missing_ambiguous_or_untrusted_release_assets(self) -> None:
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
        self._release(TEST_TAG)
        archive = self._archive(TEST_TAG)
        for issue in ("missing", "duplicate", "malformed", "mismatch"):
            with self.subTest(issue=issue):
                self._checksums(archive, issue)
                reason = "SHA-256 mismatch" if issue == "mismatch" else "SHA256SUMS"
                self._assert_refused(self._run(TEST_TAG), reason)
                self.assertFalse((self.versions / TEST_TAG).exists())

    def test_refuses_unsafe_or_conflicting_archive_without_installing(self) -> None:
        self._release(TEST_TAG)
        for issue in (
            "../escape", "evospec/_internal/../escape", "extra", "symlink member", "missing launcher", "wrong marker",
            "evospec/_internal/Docs/fixture.txt", "evospec/_internal/docs/other", "evospec/_internal/Docs/fixture.txt/other",
            "evospec/_internal/CON.txt", "evospec/_internal/unsafe ",
        ):
            with self.subTest(issue=issue):
                _ = self._archive(TEST_TAG, issue)
                self._assert_refused(self._run(TEST_TAG), "archive")
                self.assertEqual(list(self.versions.iterdir()), [])

    def test_preserves_unrelated_destination(self) -> None:
        self._release(TEST_TAG)
        if self.windows:
            _ = self._windows_fixture_acl("safe")
        else:
            self.versions.mkdir(parents=True)
        destination = self.versions / TEST_TAG
        _ = destination.write_bytes(b"unrelated\n")
        self._assert_refused(self._run(TEST_TAG), "Refusing to overwrite")
        self.assertEqual(destination.read_bytes(), b"unrelated\n")

    def _assert_windows_location_refusal(
        self, case: str, path: Path, reason: str, *, inject: bool = False, guidance: str = "",
    ) -> None:
        before = self._windows_fixture_acl(case)
        sentinel = self.versions / "unrelated.txt"
        _ = sentinel.write_bytes(b"unchanged\n")
        self._release(TEST_TAG)
        _ = self._archive(TEST_TAG)
        result = self._run(TEST_TAG, acl_error=path if inject else None)
        expected = f"{reason}: {path}"
        self._assert_refused(result, expected + "\n" if guidance else expected)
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
        self._assert_windows_location_refusal("inherited-write", self.versions, "Unsafe install directory ACL")

    @unittest.skipUnless(platform.system() == "Windows", "isolated NTFS ACL fixture")
    def test_windows_rejects_parent_replacement_rights_despite_protected_leaf(self) -> None:
        self.home /= "replacement test parent"
        self.versions = self.home / "EvoSpec/versions"
        self._assert_windows_location_refusal("parent-delete-child", self.home, "Unsafe install directory ACL")

    @unittest.skipUnless(platform.system() == "Windows", "isolated NTFS ACL fixture")
    def test_windows_rejects_non_current_principal_ancestor_with_manual_guidance(self) -> None:
        ancestor = self.home / "AppData"
        self.home = ancestor / "Local"
        self.versions = self.home / "EvoSpec/versions"
        self._assert_windows_location_refusal(
            "non-current-principal-ancestor", ancestor, "Unsafe install directory ACL",
            guidance="Verify the ZIP against SHA256SUMS, inspect it, and extract it into a new trusted local directory you own",
        )

    @unittest.skipUnless(platform.system() == "Windows", "isolated NTFS ACL fixture")
    def test_windows_rejects_indeterminate_acl(self) -> None:
        self._assert_windows_location_refusal("safe", self.versions, "Could not verify install directory ACL", inject=True)

    @unittest.skipUnless(platform.system() == "Linux", "POSIX host and symbolic-link fixtures")
    def test_posix_unsupported_platform_and_linked_install_root(self) -> None:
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
        tag = f"v{source_version(ROOT)}"
        name = self._zip_name(tag)
        archive = self.fixture / name
        _ = shutil.copyfile(Path(source) / name, archive)
        self._release(tag)
        self._checksums(archive)
        result = self._run(tag, tag)
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_short_version(tag)
        self.assertEqual(list(self.consumer.iterdir()), [])
