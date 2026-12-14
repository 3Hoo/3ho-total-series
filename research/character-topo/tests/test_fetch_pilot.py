import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from fetch_pilot import put_checked


class FetchTests(unittest.TestCase):
    def test_validates_existing_files_and_refuses_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'asset.blend'
            raw = b'demo data'
            digest = hashlib.sha256(raw).hexdigest()
            put_checked(path, digest, lambda: io.BytesIO(raw))
            self.assertEqual(path.read_bytes(), raw)
            put_checked(path, digest, lambda: self.fail('Existing file was already verified'))
            with self.assertRaisesRegex(ValueError, 'existing file'):
                put_checked(path, '0' * 64, lambda: io.BytesIO(b'replacement'))
            self.assertEqual(path.read_bytes(), raw)

    def test_mismatch_leaves_no_output_or_temporary_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'asset.blend'
            with self.assertRaisesRegex(ValueError, 'downloaded/extracted'):
                put_checked(path, '0' * 64, lambda: io.BytesIO(b'damaged'))
            self.assertEqual(list(path.parent.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
