"""Source identity, confinement and exact archive selection for local structures."""
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile, ZipInfo


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import local_structure_source as sources
from local_structure_source import SourceValidationError, local_path, verified_source


def digest(data):
    return hashlib.sha256(data).hexdigest()


class LocalStructureSourceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.root = self.workspace / "registered"
        self.root.mkdir()
        self.data = b"selected bytes\r\n\x00\xff\n"
        path = self.root / "source files" / "\u94a2 [1]"
        path.parent.mkdir()
        path.write_bytes(self.data)
        self.direct = dict(relative_path="source files/\u94a2 [1]",
                           file_size=len(self.data), sha256=digest(self.data))

    def make_zip(self, members, *, selected=None):
        archive = self.root / "package.container"
        with ZipFile(archive, "w") as package:
            for name, data in members:
                package.writestr(name, data)
        if selected is None:
            selected = members[0][0]
        return dict(self.direct, relative_path="virtual/locator-unused-by-reader",
                    archive_path=archive.name, archive_member=selected,
                    archive_sha256=digest(archive.read_bytes()))

    def assert_rejected(self, entry):
        with self.assertRaises(SourceValidationError), verified_source(entry, self.root):
            self.fail("An invalid reference reached the parser")

    def test_regular_files_keep_the_original_path_with_no_format_inference(self):
        for locator in (self.direct["relative_path"], self.direct["relative_path"].replace("/", "\\")):
            with self.subTest(locator=locator), verified_source(dict(self.direct, relative_path=locator), self.root) as path:
                self.assertEqual(path, self.root.resolve() / self.direct["relative_path"])
                self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(path.read_bytes(), self.data)

    def test_regular_file_rejects_changed_bytes_or_size(self):
        for changes in ({"file_size": 0}, {"sha256": digest(b"unrelated")},
                        {"file_size": len(self.data)+1}, {"file_size": True}):
            with self.subTest(changes=changes):
                self.assert_rejected(dict(self.direct, **changes))
        self.assert_rejected(dict(self.direct, relative_path="source files"))

    def test_direct_reference_change_during_use_is_rejected(self):
        with self.assertRaisesRegex(SourceValidationError, "reference changed"):
            with verified_source(self.direct, self.root) as path:
                info = path.stat()
                os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 10_000_000_000))

    def test_unsafe_locations_are_rejected_before_opening(self):
        locations = (
            "../other", "source files\\..\\other", "source files/./other", "/other",
            str(self.root / "outside"), r"C:other", r"C:\other", r"\\server\share\other",
            r"\\?\C:\other", "source files/file:stream", "source files/NUL.txt",
            "source files./other", "source files /other", "folder//file", "other\0file",
        )
        for location in locations:
            with self.subTest(location=location):
                self.assert_rejected(dict(self.direct, relative_path=location))

    def test_external_locations_are_rejected_before_filesystem_checks(self):
        options = (r"\\server\share\catalog", "//server/share/catalog",
                   r"\\?\C:\catalog", r"\\.\C:\catalog", r"\??\C:\catalog",
                   "https://server/catalog", "smb://server/catalog", "file:///catalog",
                   "catalog.sqlite:stream")
        with patch.object(Path, "lstat", side_effect=AssertionError("unexpected filesystem check")):
            for option in options:
                with self.subTest(option=option), self.assertRaises(SourceValidationError):
                    local_path(option)
        self.assertEqual(local_path(self.root / "missing" / "new.sqlite"),
                         self.root.resolve() / "missing" / "new.sqlite")
        self.assertEqual(local_path("."), Path.cwd().resolve())

    @unittest.skipUnless(os.name == "nt", "Windows drive type")
    def test_mapped_drive_is_rejected_before_traversing_it(self):
        with patch.object(sources, "_local_windows_drive", return_value=False) as probe:
            with patch.object(Path, "lstat", side_effect=AssertionError("unexpected filesystem check")):
                with self.assertRaises(SourceValidationError):
                    local_path(r"Z:\registered")
        probe.assert_called_once_with("Z:\\")

    def test_link_cannot_supply_bytes_from_outside_the_root(self):
        outside = self.workspace / "outside"
        outside.mkdir()
        target = outside / "target"
        target.write_bytes(self.data)
        if os.name == "nt":
            from _winapi import CreateJunction

            CreateJunction(str(outside), str(self.root / "link-folder"))
        else:
            (self.root / "link-file").symlink_to(target)
            (self.root / "link-folder").symlink_to(outside, target_is_directory=True)
            self.assert_rejected(dict(self.direct, relative_path="link-file"))
        self.assert_rejected(dict(self.direct, relative_path="link-folder/target"))

    def test_zip_uses_literal_member_name_and_removes_snapshot_after_use(self):
        names = [("nested/\u94a2 [1]?*", self.data), ("nested/\u94a2 1other", b"distractor")]
        entry = self.make_zip(names)
        with verified_source(entry, self.root) as snapshot:
            self.assertEqual(snapshot.read_bytes(), self.data)
            self.assertFalse(snapshot.is_relative_to(self.root))
            self.assertEqual(list(snapshot.parent.iterdir()), [snapshot])
        self.assertFalse(snapshot.exists())
        self.assert_rejected(dict(entry, archive_member=names[0][0].upper()))
        self.assert_rejected(dict(entry, archive_member="../unsafe"))
        self.assert_rejected(dict(entry, archive_member="other:stream"))

    def test_zip_rejects_duplicate_or_non_regular_members(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            self.assert_rejected(self.make_zip([("same", self.data), ("same", self.data)]))
        symlink = ZipInfo("link")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        entry = self.make_zip([(symlink, self.data)], selected="link")
        self.assert_rejected(entry)

    def test_zip_requires_both_the_archive_revision_and_member_revision(self):
        entry = self.make_zip([("selected", self.data), ("another", b"original")])
        self.assert_rejected(dict(entry, sha256=digest(b"wrong bytes")))
        self.assert_rejected(dict(entry, file_size=len(self.data)-1))
        self.assert_rejected(dict(entry, archive_path="../elsewhere.zip"))
        self.assert_rejected(dict(entry, archive_sha256=None))
        self.make_zip([("selected", self.data), ("another", b"modified")])
        self.assert_rejected(entry)

    def test_rar_timeout_interrupts_a_child_blocked_during_read_and_cleans_up(self):
        archive = self.root / "source.rar"
        archive.write_bytes(b"Rar!\x1a\x07\x01\x00synthetic archive signature")
        entry = dict(self.direct, archive_path=archive.name, archive_member="member",
                     archive_sha256=digest(archive.read_bytes()))
        real_popen = subprocess.Popen
        children = []

        def start_blocking_process(command, **options):
            self.assertEqual(command[1], "p")
            child = real_popen([sys.executable, "-B", "-c",
                                "import sys,time; sys.stdout.write('part'); sys.stdout.flush(); time.sleep(12)"],
                               **options)
            children.append(child)
            return child

        listing = subprocess.CompletedProcess([], 0, b"member\n")
        started = monotonic()
        with (patch.object(sources, "UNRAR_TIMEOUT_SECONDS", 0.5),
              patch.object(subprocess, "run", return_value=listing),
              patch.object(subprocess, "Popen", side_effect=start_blocking_process),
              patch.object(sources, "TemporaryDirectory",
                           side_effect=lambda **options: TemporaryDirectory(dir=self.workspace, **options))):
            with self.assertRaisesRegex(SourceValidationError, "UnRAR print timed out"):
                with verified_source(entry, self.root, unrar_path=Path(sys.executable).resolve()):
                    self.fail("An invalid reference reached the parser")
        self.assertLess(monotonic() - started, 8)
        child, = children
        self.assertIsNotNone(child.poll())
        self.assertEqual(list(self.workspace.iterdir()), [self.root])

    def test_archive_temp_directory_is_cleaned_on_provider_and_parser_errors(self):
        entry = self.make_zip([("selected", self.data)])
        with patch("local_structure_source.TemporaryDirectory",
                   side_effect=lambda **options: TemporaryDirectory(dir=self.workspace, **options)):
            self.assert_rejected(dict(entry, sha256=digest(b"bad hash")))
            self.assertEqual(list(self.workspace.iterdir()), [self.root])
            with self.assertRaisesRegex(RuntimeError, "example parser failure"):
                with verified_source(entry, self.root) as snapshot:
                    self.assertTrue(snapshot.exists())
                    raise RuntimeError("example parser failure")
            self.assertEqual(list(self.workspace.iterdir()), [self.root])


if __name__ == "__main__":
    unittest.main()
