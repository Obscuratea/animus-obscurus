from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from animus import images, paths


class CoversDir(unittest.TestCase):
    def test_needs_the_data_folder(self):
        with mock.patch.object(paths, "DATA_DIR", None), self.assertRaises(RuntimeError):
            images.covers_dir()

    def test_inside_the_data_folder(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(paths, "DATA_DIR", d):
            self.assertEqual(images.covers_dir(), os.path.join(d, "covers"))
            self.assertTrue(os.path.isdir(os.path.join(d, "covers")))


if __name__ == "__main__":
    unittest.main()
