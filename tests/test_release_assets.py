from __future__ import annotations

import base64
import hashlib
import os
import stat
import tarfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

from scripts.assemble_release_assets import assemble_release_assets, validate_release_assets
from tests._tempdir import TemporaryDirectory

VERSION = "1.2.3"
LABEL = f"evospec-{VERSION}"
WHEEL = LABEL + "-py3-none-any.whl"
SDIST = LABEL + ".tar.gz"
INFO = LABEL + ".dist-info/"
METADATA = b"Name: evospec\nVersion: 1.2.3\nLicense-Expression: MIT\nLicense-File: LICENSE\nRequires-Python: >=3.11\n"
SCRIPTS = b"""[console_scripts]
evospec = evospec.cli:main
evospec-agent = evospec.agent_protocol:main
evospec-agent-protocol = evospec.agent_protocol:main
"""
SOURCE = {
    ".project-version": b"v1.2.3",
    "LICENSE": b"test license",
    "README.md": b"# Fixture",
    "MANIFEST.in": b"include .project-version\n",
    "pyproject.toml": b'[project]\nname = "evospec"\ndynamic = ["version"]\nrequires-python = ">=3.11"\n',
    "setup.py": b"# build fixture\n",
    "evospec/data.txt": b"packaged fixture\n",
}
SDIST_CONTENTS = SOURCE | {
    "PKG-INFO": METADATA,
    "setup.cfg": b"[egg_info]\ntag_build = \ntag_date = 0\n",
    "evospec.egg-info/PKG-INFO": METADATA,
    "evospec.egg-info/SOURCES.txt": b"",
    "evospec.egg-info/dependency_links.txt": b"",
    "evospec.egg-info/entry_points.txt": SCRIPTS,
    "evospec.egg-info/top_level.txt": b"evospec\n",
}
WHEEL_CONTENTS = {
    "evospec/data.txt": SOURCE["evospec/data.txt"],
    INFO + "METADATA": METADATA,
    INFO + "entry_points.txt": SCRIPTS,
    INFO + "WHEEL": b"Root-Is-Purelib: true\nTag: py3-none-any\n",
    INFO + "top_level.txt": b"evospec\n",
    INFO + "licenses/LICENSE": SOURCE["LICENSE"],
}


def _checkout(root: Path) -> Path:
    for name, data in SOURCE.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        _ = path.write_bytes(data)
    return root


def _sdist(archive: tarfile.TarFile, contents: dict[str, bytes]) -> None:
    directory = tarfile.TarInfo(LABEL)
    directory.type = tarfile.DIRTYPE
    archive.addfile(directory)
    for name, data in contents.items():
        member = tarfile.TarInfo(f"{LABEL}/{name}")
        member.size = len(data)
        archive.addfile(member, BytesIO(data))


def _wheel(path: Path, contents: dict[str, bytes], *, bad_record: bool = False, link: bool = False) -> None:
    records: list[str] = []
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in contents.items():
            member = zipfile.ZipInfo(name)
            if link and name == "evospec/data.txt":
                member.external_attr = stat.S_IFLNK << 16
            archive.writestr(member, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
            records.append(f"{name},sha256={'wrong' if bad_record else digest},{len(data)}\n")
        archive.writestr(INFO + "RECORD", "".join(records) + f"{INFO}RECORD,,\n")


class ReleaseAssetTests(unittest.TestCase):
    def __init__(self, methodName: str = "runTest") -> None:
        super().__init__(methodName)
        self.root: Path
        self.checkout: Path
        self.incoming: Path
        self.output: Path

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.checkout = _checkout(self.root / "source")
        self.incoming = self.root / "input"
        self.incoming.mkdir()
        self.output = self.root / "release"
        _wheel(self.incoming / WHEEL, WHEEL_CONTENTS)
        with tarfile.open(self.incoming / SDIST, "w:gz") as archive:
            _sdist(archive, SDIST_CONTENTS)

    def _assemble(self) -> None:
        assemble_release_assets(VERSION, self.incoming, self.output, self.checkout)

    def test_exact_bytes_and_manifest_round_trip_without_overwriting(self) -> None:
        self._assemble()
        validate_release_assets(VERSION, self.output, self.checkout)
        with self.assertRaises(FileExistsError):
            self._assemble()
        self.assertEqual({path.name for path in self.output.iterdir()}, {"SHA256SUMS", WHEEL, SDIST})
        records: list[str] = []
        for name in WHEEL, SDIST:
            payload = (self.incoming / name).read_bytes()
            self.assertEqual((self.output / name).read_bytes(), payload)
            records.append(f"{hashlib.sha256(payload).hexdigest()}  {name}\n")
        manifest = self.output / "SHA256SUMS"
        expected = "".join(records).encode("ascii")
        self.assertEqual(manifest.read_bytes(), expected)
        for wrong in (expected.splitlines(keepends=True)[0], expected + expected, expected.replace(b"  ", b" *")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                _ = manifest.write_bytes(wrong)
                validate_release_assets(VERSION, self.output, self.checkout)
        _ = manifest.write_bytes(expected)
        _ = (self.output / WHEEL).write_bytes(b"changed bytes")
        with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
            validate_release_assets(VERSION, self.output, self.checkout)

    def test_missing_extra_wrong_version_and_linked_inputs_are_refused(self) -> None:
        sdist = self.incoming / SDIST
        wrong = sdist.with_name("evospec-9.8.7.tar.gz")
        _ = sdist.rename(wrong)
        with self.assertRaisesRegex(ValueError, "exactly"):
            self._assemble()
        os.link(wrong, sdist)
        with self.assertRaisesRegex(ValueError, "exactly"):
            self._assemble()
        _ = wrong.rename(self.root / wrong.name)
        with self.assertRaisesRegex(ValueError, "unlinked"):
            self._assemble()
        self.assertFalse(self.output.exists())

    def test_wheel_rejects_wrong_metadata_scripts_license_content_and_record(self) -> None:
        for name, data in (
            (INFO + "METADATA", METADATA.replace(b"1.2.3", b"9.8.7")),
            (INFO + "METADATA", METADATA + b"Requires-Dist: unexpected\n"),
            (INFO + "entry_points.txt", SCRIPTS.replace(b"evospec.cli:main", b"other:main")),
            (INFO + "licenses/LICENSE", b"wrong license"),
            ("evospec/data.txt", b"unexpected content"),
            ("evospec/DATA.txt", b"ambiguous content"),
            ("../unsafe.txt", b"unexpected"),
        ):
            with self.subTest(name=name, data=data), self.assertRaises(ValueError):
                _wheel(self.incoming / WHEEL, WHEEL_CONTENTS | {name: data})
                self._assemble()
        for options in ({"bad_record": True}, {"link": True}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                _wheel(self.incoming / WHEEL, WHEEL_CONTENTS, **options)
                self._assemble()
        self.assertFalse(self.output.exists())

    def test_sdist_rejects_wrong_source_authority_or_build_configuration(self) -> None:
        for name, data in (
            (".project-version", b"v9.8.7"),
            ("evospec/data.txt", b"unexpected content"),
            ("setup.cfg", b"[options]\ninstall_requires = unexpected\n"),
            ("evospec.egg-info/SOURCES.txt", b"unverified.txt\n"),
            ("evospec.egg-info/dependency_links.txt", b"https://example.invalid/\n"),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                with tarfile.open(self.incoming / SDIST, "w:gz") as archive:
                    _sdist(archive, SDIST_CONTENTS | {name: data})
                self._assemble()
        self.assertFalse(self.output.exists())


class SdistPreflightTests(unittest.TestCase):
    def test_extracts_accepted_single_root_sdist(self) -> None:
        from tests.installed_runtime_smoke import _extract_sdist

        stream = BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as archive:
            _sdist(archive, SDIST_CONTENTS)
        stream.seek(0)
        with TemporaryDirectory() as temporary, tarfile.open(fileobj=stream) as archive:
            workspace = Path(temporary)
            checkout = _checkout(workspace / "checkout")
            extracted = _extract_sdist(archive, checkout, VERSION, workspace / "source")
            self.assertEqual(extracted, workspace / "source" / LABEL)
            self.assertEqual({name: (extracted / name).read_bytes() for name in SDIST_CONTENTS}, SDIST_CONTENTS)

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
