from __future__ import annotations

import hashlib
import tarfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Final
from unittest.mock import Mock

from tests._tempdir import TemporaryDirectory

LICENSE_MEMBER: Final = "evospec/_internal/LICENSE"
VERSION_MEMBER: Final = "evospec/_internal/.project-version"
ROOT: Final = Path(__file__).parents[1]
CANONICAL_LICENSE: Final = (ROOT / "LICENSE").read_bytes().replace(b"\r\n", b"\n")


class ReleaseAssetTests(unittest.TestCase):
    def test_assembly_carries_forward_exact_payload_bytes_and_sorted_checksums(self) -> None:
        from scripts.assemble_release_assets import assemble_release_assets

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            incoming = root / "incoming"
            incoming.mkdir()
            originals: dict[str, bytes] = {}
            for platform in ("windows-x86_64", "linux-x86_64"):
                asset = self._native_zip(incoming, platform, version="0.7.0")
                originals[asset.name] = asset.read_bytes()
            for name in ("install-evospec.ps1", "install-evospec.sh"):
                originals[name] = (ROOT / "scripts" / name).read_bytes()
            output = root / "release"
            assembled = assemble_release_assets("0.7.0", incoming, output)
            with self.assertRaises(FileExistsError):
                assemble_release_assets("0.7.0", incoming, output)

            expected = [
                "evospec-0.7.0-linux-x86_64.zip",
                "evospec-0.7.0-windows-x86_64.zip",
                "install-evospec.ps1",
                "install-evospec.sh",
            ]
            self.assertEqual([path.name for path in assembled], expected)
            self.assertEqual(sorted(path.name for path in output.iterdir()), ["SHA256SUMS", *expected])
            self.assertEqual({path.name: path.read_bytes() for path in assembled}, originals)
            self.assertEqual(
                (output / "SHA256SUMS").read_bytes(),
                "".join(f"{hashlib.sha256(originals[name]).hexdigest()}  {name}\n" for name in expected).encode("ascii"),
            )

    def test_assembly_rejects_missing_or_extra_archive_input(self) -> None:
        from scripts.assemble_release_assets import assemble_release_assets

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            incoming = root / "incoming"
            incoming.mkdir()
            _ = self._native_zip(incoming, "windows-x86_64")
            output = root / "release"
            with self.assertRaisesRegex(ValueError, "exactly the two"):
                _ = assemble_release_assets("1.2.3", incoming, output)
            _ = self._native_zip(incoming, "linux-x86_64")
            (incoming / "notes.txt").touch()
            with self.assertRaisesRegex(ValueError, "exactly the two"):
                _ = assemble_release_assets("1.2.3", incoming, output)
            self.assertFalse(output.exists())

    def test_platform_asset_uses_platform_public_names(self) -> None:
        # Given: a Windows native bundle with its three public executables
        from scripts.assemble_release_assets import (
            assemble_platform_asset,
            validate_platform_asset,
        )

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = self._bundle(root / "windows", "windows-x86_64")
            output = root / "native"

            # When: a single platform asset is assembled and then validated
            asset = assemble_platform_asset("1.2.3", "windows-x86_64", bundle, output)
            validate_platform_asset("1.2.3", "windows-x86_64", output)

            # Then: it uses the Windows public executable name and safe archive layout
            self.assertEqual(asset.name, "evospec-1.2.3-windows-x86_64.zip")
            with zipfile.ZipFile(asset) as archive:
                self.assertIn("evospec/evospec.exe", archive.namelist())

    def test_zip_member_preflight_rejects_ambiguous_in_memory_metadata(self) -> None:
        from scripts.assemble_release_assets import _validate_zip_members

        name = "evospec/_internal/Docs/guide.txt"
        regular = self._zip_member(name)
        _validate_zip_members([regular], set())
        for field, value in (
            ("orig_filename", name + ".other"),
            ("extra", b"extra metadata"),
            ("flag_bits", 8),
            ("external_attr", regular.external_attr | 0x10),
        ):
            member = self._zip_member(name)
            setattr(member, field, value)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "unsafe member metadata"):
                _validate_zip_members([member], set())
        for collision in (name, "evospec/_internal/docs/notes.txt", name + "/notes.txt"):
            with self.subTest(collision=collision), self.assertRaises(ValueError):
                _validate_zip_members([regular, self._zip_member(collision)], set())

    def test_platform_validation_rejects_missing_or_inexact_license(self) -> None:
        from scripts.assemble_release_assets import assemble_platform_asset, validate_platform_asset

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = self._bundle(root / "windows", "windows-x86_64")
            output = root / "native"
            asset = assemble_platform_asset("1.2.3", "windows-x86_64", bundle, output)
            with zipfile.ZipFile(asset) as archive:
                entries = [(member, archive.read(member)) for member in archive.infolist()]
                self.assertEqual(archive.read(LICENSE_MEMBER), CANONICAL_LICENSE)

            for name, notice in (
                ("missing", None),
                ("same-length mutation", bytes([CANONICAL_LICENSE[0] ^ 1]) + CANONICAL_LICENSE[1:]),
                ("noncanonical CRLF", CANONICAL_LICENSE.replace(b"\n", b"\r\n")),
            ):
                with self.subTest(notice=name):
                    with zipfile.ZipFile(asset, "w") as archive:
                        for member, data in entries:
                            if member.filename == LICENSE_MEMBER:
                                if notice is None:
                                    continue
                                data = notice
                            archive.writestr(member, data)
                    with self.assertRaisesRegex(ValueError, LICENSE_MEMBER):
                        validate_platform_asset("1.2.3", "windows-x86_64", output)

    def test_platform_asset_rejects_inconsistent_payload_version(self) -> None:
        from scripts.assemble_release_assets import assemble_platform_asset

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = self._bundle(root / "windows", "windows-x86_64")
            with self.assertRaisesRegex(ValueError, "unsupported release platform"):
                assemble_platform_asset("1.2.3", "macos-arm64", bundle, root / "macos")
            with self.assertRaisesRegex(ValueError, "version disagrees"):
                assemble_platform_asset("1.2.4", "windows-x86_64", bundle, root / "out")

    def _bundle(self, root: Path, platform: str) -> Path:
        (root / "_internal").mkdir(parents=True)
        (root / "_internal" / "payload.txt").write_text(platform, encoding="utf-8")
        (root / "_internal" / ".project-version").write_bytes(b"v1.2.3")
        for name in ("evospec", "evospec-agent", "evospec-agent-protocol"):
            launcher = root / (name + (".exe" if platform.startswith("windows") else ""))
            launcher.touch()
            launcher.chmod(0o755)
        return root

    @staticmethod
    def _zip_member(name: str, executable: bool = False) -> zipfile.ZipInfo:
        member = zipfile.ZipInfo(name)
        member.external_attr = (0o100755 if executable else 0o100644) << 16
        return member

    def _native_zip(self, directory: Path, platform: str, *, version: str = "1.2.3") -> Path:
        path = directory / f"evospec-{version}-{platform}.zip"
        suffix = ".exe" if platform == "windows-x86_64" else ""
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(self._zip_member(LICENSE_MEMBER), CANONICAL_LICENSE)
            archive.writestr(self._zip_member(VERSION_MEMBER), f"v{version}".encode("ascii"))
            for launcher in ("evospec", "evospec-agent", "evospec-agent-protocol"):
                archive.writestr(self._zip_member(f"evospec/{launcher}{suffix}", executable=not suffix), platform)
        return path


class SdistPreflightTests(unittest.TestCase):
    def test_extracts_accepted_single_root_sdist(self) -> None:
        from tests.installed_runtime_smoke import _extract_sdist

        label = "evospec-1.2.3"
        directory = tarfile.TarInfo(label)
        directory.type = tarfile.DIRTYPE
        files = {
            "PKG-INFO": b"Name: evospec\nVersion: 1.2.3\nLicense-Expression: MIT\nLicense-File: LICENSE\n",
            ".project-version": b"v1.2.3",
            "LICENSE": b"test license\n",
            "pyproject.toml": b"[project]\n",
            "setup.py": b"# fixture\n",
            "evospec/data.txt": b"packaged fixture\n",
        }
        stream = BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as archive:
            archive.addfile(directory)
            for name, data in files.items():
                member = tarfile.TarInfo(f"{label}/{name}")
                member.size = len(data)
                archive.addfile(member, BytesIO(data))
        stream.seek(0)
        with TemporaryDirectory() as temporary, tarfile.open(fileobj=stream) as archive:
            workspace = Path(temporary)
            package = workspace / "checkout/evospec"
            package.mkdir(parents=True)
            _ = (package / "data.txt").write_bytes(files["evospec/data.txt"])
            extracted = _extract_sdist(archive, package.parent, "1.2.3", workspace / "source")
            self.assertEqual(extracted, workspace / "source" / label)
            self.assertEqual({name: (extracted / name).read_bytes() for name in files}, files)

    def test_rejects_member_metadata_before_reading_or_extracting_payload(self) -> None:
        from tests.installed_runtime_smoke import _extract_sdist

        label = "evospec-1.2.3"
        directory = tarfile.TarInfo(label)
        directory.type = tarfile.DIRTYPE
        member = tarfile.TarInfo(f"{label}/notes.txt")
        for extras in (
            [tarfile.TarInfo("another-project/notes.txt")],
            [member, member],
            [member, tarfile.TarInfo(f"{label}/Notes.txt")],
            [member, tarfile.TarInfo(f"{label}/notes.txt/guide.txt")],
            *([self._typed_member(f"{label}/entry", kind)] for kind in (tarfile.LNKTYPE, tarfile.SYMTYPE, tarfile.FIFOTYPE)),
        ):
            archive = Mock(spec=tarfile.TarFile)
            archive.getmembers.return_value = [directory, *extras]
            with self.subTest(extras=extras), self.assertRaises(ValueError):
                _extract_sdist(archive, Path("unused-checkout"), "1.2.3", Path("unused-destination"))
            archive.extractfile.assert_not_called()
            archive.extractall.assert_not_called()

    @staticmethod
    def _typed_member(name: str, kind: bytes) -> tarfile.TarInfo:
        member = tarfile.TarInfo(name)
        member.type = kind
        return member
