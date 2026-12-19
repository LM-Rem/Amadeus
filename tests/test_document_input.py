import os
from dataclasses import FrozenInstanceError
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus.document_input import Document, _decode, read_document


class DocumentTest(unittest.TestCase):
    def test_decode_limits_and_normalization(self):
        self.assertEqual(_decode(b"\xef\xbb\xbfhello\r\n\rfirst\tline\n", "markdown"),
                         Document(("hello", "", "first\tline"), "markdown"))
        self.assertEqual(len(_decode(b"x\n" * 160, "txt").lines), 160)
        self.assertEqual(len(_decode(b"a" * 4096, "txt").lines[0]), 4096)
        for data in (b"x\n" * 161, b"a" * 4097, b"", b" \t\n", b"\xff\xfeh",
                     b"\x00x", b"\x1bx", "a\u202eb".encode(), "a\u2066b".encode(),
                     "a\u2028b".encode()):
            with self.subTest(data=data[:6]), self.assertRaises(ValueError):
                _decode(data, "txt")

    def test_nonlocal_path_and_alias_rejected_before_os_open(self):
        paths = (r"\\server\share\file.txt", r"\\?\D:\file.txt", "relative.txt",
                 r"D:\base\file.txt:extra", r"D:\base\..\file.txt", r"D:\COM1.txt",
                 r"D:\folder. \file.txt", r"D:\base\file.pdf")
        with patch("amadeus.document_input._fixed_file") as opened:
            for path in paths:
                with self.subTest(path=path), self.assertRaises(ValueError) as error:
                    read_document(path)
                self.assertNotIn(path, str(error.exception))
            opened.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows file handle guarantees")
    def test_actual_snapshot_directory_and_junction(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / "sample.MD"
            original.write_bytes(b"original\r\n\r\nline3\n")
            doc = read_document(original)
            self.assertEqual(doc.kind, "markdown")
            self.assertEqual(doc.lines, ("original", "", "line3"))
            original.write_text("changed", encoding="utf-8")
            self.assertEqual(doc.lines[0], "original")
            with self.assertRaises(FrozenInstanceError):
                doc.lines = ()
            directory = root / "dir.txt"
            directory.mkdir()
            with self.assertRaises(ValueError):
                read_document(directory)
            target = root / "real"
            target.mkdir()
            (target / "source.txt").write_text("never read through junction", encoding="utf-8")
            link = root / "junction"
            outcome = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
                                     capture_output=True)
            self.assertEqual(outcome.returncode, 0)
            try:
                with patch("amadeus.document_input.os.read") as read:
                    with self.assertRaises(ValueError):
                        read_document(link / "source.txt")
                    read.assert_not_called()
            finally:
                link.rmdir()

    @unittest.skipUnless(os.name == "nt", "Windows drive type")
    def test_mapped_drive_is_refused_before_handle_open(self):
        with patch("ctypes.WinDLL") as dll:
            api = dll.return_value
            api.GetDriveTypeW.return_value = 4  # DRIVE_REMOTE
            with self.assertRaisesRegex(ValueError, "映射"):
                read_document(r"Z:\mapped.txt")
            api.CreateFileW.assert_not_called()


    @unittest.skipUnless(os.name == "nt", "Windows file handle read")
    def test_short_reads_are_reassembled_and_do_not_bypass_limit(self):
        with TemporaryDirectory() as tmp:
            item = Path(tmp) / "read.txt"
            item.write_bytes(b"synthetic")
            with patch("amadeus.document_input.os.read", side_effect=[b"fir", b"st", b""]) as read:
                self.assertEqual(read_document(item).lines, ("first",))
                self.assertEqual([call.args[1] for call in read.call_args_list], [4097, 4094, 4092])
                self.assertEqual(len({call.args[0] for call in read.call_args_list}), 1)
            with patch("amadeus.document_input.os.read", side_effect=[b"x" * 4096, b"y"]) as read:
                with self.assertRaisesRegex(ValueError, "4096"):
                    read_document(item)
                self.assertEqual([call.args[1] for call in read.call_args_list], [4097, 1])
