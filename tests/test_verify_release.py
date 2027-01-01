"""Tiny synthetic app binaries in real ZIPs. No installed app or platform needed."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from scripts.build_release import RELEASE_FILES, ROOT
from scripts.runtime_assets import runtime_files
from scripts.verify_release import main, verify_archive


MAC = "ChatArchiveTool.app/Contents/"
WINDOWS = "ChatArchiveTool/_internal/"
WIN_EXE = "ChatArchiveTool/ChatArchiveTool.exe"
VERSION = (ROOT / "VERSION").read_text(encoding="ascii").strip()


def checksum(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_bytes(f"{digest}  {path.name}\n".encode())


class VerifyReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = {name: (ROOT / name).read_bytes() for name in RELEASE_FILES}
        cls.assets = {name: (ROOT / name).read_bytes() for name in runtime_files(ROOT)}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def package(self, platform="Windows-x64", version=VERSION, *, changes=None,
                links=None, subdir="", root=None, executable=True):
        directory = self.directory / subdir
        directory.mkdir(exist_ok=True)
        path = directory / f"ChatArchiveTool-{version}-{platform}.zip"
        root = root or path.stem
        mac = platform.startswith("macOS")
        resources = MAC + "Resources/" if mac else WINDOWS
        files = dict(self.docs)
        files.update({resources + name: data for name, data in self.assets.items()})
        if mac:
            files[MAC + "MacOS/ChatArchiveTool"] = b"launcher"
            files[MAC + "MacOS/ChatArchiveToolBackend"] = b"backend"
        else:
            files[WIN_EXE] = b"windows-placeholder"
        files.update(changes or {})
        with ZipFile(path, "w") as archive:
            archive.writestr(root + "/", b"")
            if mac:
                archive.writestr("__MACOSX/", b"")
                archive.writestr(f"__MACOSX/{root}/._README.md", b"metadata")
            for name, data in files.items():
                if data is None:
                    continue
                info = ZipInfo(root + "/" + name)
                # Windows ZipInfo normalizes backslashes when constructed. Keep
                # the raw name so hostile path fixtures are identical on all OSes.
                info.filename = info.orig_filename
                info.create_system = 3 if mac else 0
                if executable and name.startswith(MAC + "MacOS/"):
                    info.external_attr = (stat.S_IFREG | 0o755) << 16
                archive.writestr(info, data)
            for name, target in (links or {}).items():
                info = ZipInfo(root + "/" + name)
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, target)
        checksum(path)
        return path

    def test_mac_ditto_and_pyinstaller_links_are_read_only(self):
        for platform in ("macOS-AppleSilicon", "macOS-Intel"):
            with self.subTest(platform=platform), patch.object(ZipFile, "extractall", side_effect=AssertionError), \
                    patch.object(ZipFile, "extract", side_effect=AssertionError):
                archive = self.package(platform, links={
                    MAC + "Frameworks/web": "../Resources/web",
                    MAC + "Frameworks/VERSION": "../Resources/VERSION",
                })
                before = archive.read_bytes()
                self.assertIsNone(verify_archive(archive))
                self.assertEqual(before, archive.read_bytes())

    def test_appledouble_is_not_an_unchecked_payload_directory(self):
        for name in ("personal.txt", "._report-history.local.json", "../._README.md"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "元数据|危险"):
                path = self.package("macOS-AppleSilicon")
                with ZipFile(path, "a") as archive:
                    archive.writestr(f"__MACOSX/{path.stem}/{name}", b"unexpected")
                checksum(path)
                verify_archive(path)

    def test_windows_dev_accepts_text_line_endings_only(self):
        def flip(text):
            return text.replace(b"\r\n", b"\n") if b"\r\n" in text else text.replace(b"\n", b"\r\n")

        changes = {WINDOWS + name: flip(self.assets[name]) for name in ("web/index.html", "VERSION")}
        changes["README.md"] = flip(self.docs["README.md"])
        verify_archive(self.package(version="dev", changes=changes))
        changes[WINDOWS + "VERSION"] = b"dev\n"
        with self.assertRaisesRegex(ValueError, "VERSION"):
            verify_archive(self.package(version="dev", changes=changes))
        image = "docs/images/quick-start.png"
        with self.assertRaisesRegex(ValueError, "quick-start.png"):
            verify_archive(self.package(changes={image: flip(self.docs[image])}))

    def test_missing_and_stale_assets_and_unexpected_files(self):
        cases = {
            "docs/architecture.md": None, "README.md": b"stale",
            "docs/personal.md": b"private", WINDOWS + "web/unreviewed.js": b"private",
            WINDOWS + "web/index.html": None, WINDOWS + "web/app.js": b"stale",
            WINDOWS + "web/report.css": b"stale", WINDOWS + "web/report_png.js": None,
            WINDOWS + "examples/synthetic-chat/messages.jsonl": b"private",
            WINDOWS + "vendor/wechat_export/__pycache__/module.pyc": b"cache",
        }
        for name, data in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError) as failure:
                verify_archive(self.package(changes={name: data}))
            self.assertIn(name, str(failure.exception))

    def test_personal_state_and_regression_directories_are_blocked_inside_bundle(self):
        for name in ("pending-report.local.json", "report-history.local.key", "logs/startup.log",
                     "tests/private.txt", ".test-work/sessions/record.txt", "chat/messages.jsonl",
                     "reports/report-data.json", "exports/", "secrets/.env"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "意外夹带"):
                verify_archive(self.package(changes={WINDOWS + name: b""}))

    def test_platform_root_version_and_binary_checks(self):
        for kw in ({"root": "other"}, {"version": "v9999.1.1"}, {"platform": "Windows-x86"},
                   {"changes": {WIN_EXE: None}}, {"changes": {WIN_EXE: b""}},
                   {"platform": "macOS-Intel", "changes": {MAC + "MacOS/ChatArchiveToolBackend": None}},
                   {"platform": "macOS-AppleSilicon", "executable": False}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                verify_archive(self.package(**kw))

    def test_checksum_binds_single_line_to_exact_filename(self):
        archive = self.package()
        sidecar = archive.with_suffix(".zip.sha256")
        original = sidecar.read_bytes()
        sidecar.unlink()
        with self.assertRaisesRegex(ValueError, "sha256"):
            verify_archive(archive)
        for data in (original.replace(archive.name.encode(), b"other.zip"), original + original,
                     original.replace(b"\n", b"\r\n"), b"0" * 64 + original[64:]):
            with self.subTest(data=data), self.assertRaises(ValueError):
                sidecar.write_bytes(data)
                verify_archive(archive)

    def test_crc_rechecked_after_new_checksum(self):
        path = self.package()
        path.write_bytes(path.read_bytes().replace(b"windows-placeholder", b"windows-fake-binary"))
        checksum(path)
        with self.assertRaisesRegex(ValueError, "CRC.*ChatArchiveTool.exe"):
            verify_archive(path)

    def test_unsafe_and_conflicting_paths(self):
        for name in ("../outside", "C:/Windows", "hidden\\outside", "test:stream", "dir/./x",
                     "a//b", "NUL.txt", "README.MD", WINDOWS + "VERSION/file"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "危险|重复|子路径"):
                verify_archive(self.package(changes={name: b"unsafe"}))

    def test_disallow_link_escapes_windows_links_and_shadowing(self):
        link = MAC + "Frameworks/web"
        for target in ("../../outside", "/tmp/other", "C:\\absolute", "subdir/../../other"):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "符号链接"):
                verify_archive(self.package("macOS-Intel", links={link: target}))
        with self.assertRaisesRegex(ValueError, "子路径"):
            verify_archive(self.package("macOS-Intel", links={link: "../Resources/web"},
                                        changes={link + "/app.js": b"shadow"}))
        with self.assertRaisesRegex(ValueError, "符号链接"):
            verify_archive(self.package(links={WINDOWS + "alias": "VERSION"}))

    def test_explicit_cli_inputs_and_ci_subdirectories(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            with self.assertRaises(SystemExit):
                main([])
            self.assertEqual(main([str(self.directory)]), 1)
            first = self.package(subdir="Windows-x64")
            second = self.package("macOS-Intel")
            (self.directory / "unrelated.zip").write_bytes(b"ignore")
            self.assertEqual(main([str(self.directory)]), 0)
            self.assertIn(first.name, out.getvalue())
            self.assertIn(second.name, out.getvalue())
            first.with_suffix(".zip.sha256").unlink()
            self.assertEqual(main([str(first), str(second)]), 1)
            self.assertIn(first.name, err.getvalue())
            self.assertEqual(out.getvalue().count(second.name), 2)


if __name__ == "__main__":
    unittest.main()
