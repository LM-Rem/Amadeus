import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from research.clients.resource_check import child, tensor_count


class ResourceTest(unittest.TestCase):
    def test_weights(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "mock.safetensors"
            for interval, payload, valid in (([0, 4], b"abcd", True), ([0, 4], b"abc", False),
                                             ([1, 4], b"abcd", False), ([0, 2], b"abcd", False)):
                header = json.dumps({"test": {"data_offsets": interval}}).encode()
                path.write_bytes(len(header).to_bytes(8, "little") + header + payload)
                if valid:
                    self.assertEqual(tensor_count(path), 1)
                else:
                    with self.assertRaises(ValueError):
                        tensor_count(path)

    def test_resource_paths(self):
        with TemporaryDirectory() as tmp:
            pack = Path(tmp) / "pack"
            pack.mkdir()
            (pack.parent / "outside").touch()
            for name in ("../outside", "absent"):
                with self.assertRaises(ValueError):
                    child(pack, name)
