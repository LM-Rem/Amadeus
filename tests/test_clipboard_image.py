from io import BytesIO
import struct
import unittest
from unittest.mock import Mock, patch

from amadeus.clipboard_image import CF_DIB, CF_DIBV5, MAX_DIB, decode_dib, read_png
from amadeus.core import Refused


def dib24(width=1, height=2):
    return (struct.pack("<IiiHHIIiiII", 40,width,height,1,24,0,0,0,0,0,0)
            + bytes((255,0,0,99, 0,0,255,96)))


def v5():
    header = bytearray(124)
    struct.pack_into("<IiiHHIIiiII", header,0,124,2,-1,1,32,3,8,0,0,0,0)
    struct.pack_into("<IIII", header,40,0xff0000,0xff00,0xff,0xff000000)
    struct.pack_into("<I", header,56,0x4d424544)
    struct.pack_into("<II", header,112,132,8)
    return bytes(header) + bytes((0,255,0,255, 0,0,255,0)) + b"ICC-test"


class ClipboardImageTest(unittest.TestCase):
    def test_rgb_pixel_rows_and_alpha_are_sanitized(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Optional Pillow not installed")
        for raw, pixels in (
            (dib24(), [(255,0,0),(0,0,255)]),
            (v5(), [(0,255,0),(255,255,255)]),
        ):
            png = decode_dib(raw)
            self.assertNotIn(b"ICC-test", png)
            with Image.open(BytesIO(png)) as image:
                self.assertEqual(image.mode, "RGB")
                self.assertEqual([image.getpixel((i % image.width, i // image.width))
                                  for i in range(len(pixels))], pixels)

    def test_refuse_dimensions_truncation_compression_and_profile_overlap(self):
        compressed = bytearray(dib24())
        struct.pack_into("<I", compressed,16,5)
        overlap = bytearray(v5())
        struct.pack_into("<I", overlap,112,124)
        for raw in (b"", dib24()[:-1], dib24(4097), dib24(height=-(2**31)),
                    bytes(compressed), bytes(overlap)):
            with self.subTest(length=len(raw)), self.assertRaises(Refused):
                decode_dib(raw)

    def test_readonly_requests_only_dib_and_releases_handles(self):
        raw = dib24()
        opening,close,get,size,lock,unlock,read = (
            Mock(return_value=True),Mock(),Mock(return_value=42),
            Mock(return_value=len(raw)),Mock(return_value=77),Mock(),Mock(return_value=raw),
        )
        for fmts, allow in (([13,15,0],None),([2,0],None),([2,CF_DIB],CF_DIB),
                            ([13,15,CF_DIBV5],CF_DIBV5)):
            get.reset_mock(); read.reset_mock(); close.reset_mock(); unlock.reset_mock()
            enum = Mock(side_effect=fmts)
            with patch("amadeus.clipboard_image._windows_clipboard",
                       return_value=(opening,close,enum,get,size,lock,unlock,read)), \
                    patch("amadeus.clipboard_image.decode_dib",return_value=b"sanitized") as decoded:
                if allow:
                    self.assertEqual(read_png(), b"sanitized")
                    get.assert_called_once_with(allow)
                    unlock.assert_called_once_with(42)
                    read.assert_called_once_with(77,len(raw))
                    decoded.assert_called_once_with(raw)
                else:
                    with self.assertRaises(Refused):
                        read_png()
                    get.assert_not_called()
                    read.assert_not_called()
                    decoded.assert_not_called()
                close.assert_called_once()

    def test_dib_size_checked_before_lock_and_busy_not_closed(self):
        closing, lock, read = Mock(), Mock(), Mock()
        api = (Mock(return_value=True),closing,Mock(return_value=CF_DIB),
               Mock(return_value=2),Mock(return_value=MAX_DIB+1),lock,Mock(),read)
        for candidate in (api, (Mock(return_value=False),*api[1:])):
            with patch("amadeus.clipboard_image._windows_clipboard",return_value=candidate):
                with self.assertRaises(Refused):
                    read_png()
        closing.assert_called_once()
        lock.assert_not_called()
        read.assert_not_called()

