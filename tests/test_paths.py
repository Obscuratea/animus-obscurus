from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

from animus import paths


class DataDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = os.path.join(self.tmp.name, "app")
        os.makedirs(self.app)

    def tearDown(self):
        self.tmp.cleanup()

    def portable(self):
        open(os.path.join(self.app, "portable"), "w").close()

    def test_order_on_every_platform(self):
        env = {"ANIMUS_DATA": "/env/data", "HOME": "/home/u", "APPDATA": r"C:\Users\u\AppData\Roaming"}
        for plat in ("linux", "win32", "darwin"):
            with self.subTest(plat), mock.patch.object(sys, "platform", plat):
                self.portable()
                self.assertEqual(paths.data_dir(["8790", "--data", "/given"], env, self.app), os.path.abspath("/given"))
                self.assertEqual(paths.data_dir(["--data=/given2"], env, self.app), os.path.abspath("/given2"))
                self.assertEqual(paths.data_dir([], env, self.app), os.path.abspath("/env/data"))
                no_env = {k: v for k, v in env.items() if k != "ANIMUS_DATA"}
                self.assertEqual(paths.data_dir([], no_env, self.app), os.path.join(self.app, "data"))
                os.remove(os.path.join(self.app, "portable"))
                self.assertNotEqual(paths.data_dir([], no_env, self.app), os.path.join(self.app, "data"))

    def test_platform_defaults(self):
        with mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(paths.data_dir([], {"HOME": "/home/u"}, self.app), "/home/u/.local/share/animus-obscurus")
            self.assertEqual(paths.data_dir([], {"HOME": "/home/u", "XDG_DATA_HOME": "/xdg"}, self.app),
                             "/xdg/animus-obscurus")
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(paths.data_dir([], {"APPDATA": "/roaming", "HOME": "/home/u"}, self.app),
                             os.path.join("/roaming", "Animus Obscurus"))
            self.assertEqual(paths.data_dir([], {"USERPROFILE": "/users/u"}, self.app),
                             os.path.join("/users/u", "AppData", "Roaming", "Animus Obscurus"))
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(paths.data_dir([], {"HOME": "/Users/u"}, self.app),
                             "/Users/u/Library/Application Support/Animus Obscurus")

    def test_legacy_dir(self):
        data = os.path.join(self.tmp.name, "data")
        os.makedirs(data)
        self.assertIsNone(paths.legacy_dir(self.app, data))
        open(os.path.join(data, paths.V1_SHEET), "w").close()
        self.assertEqual(paths.legacy_dir(self.app, data), data)
        os.makedirs(os.path.join(self.app, "data"))
        open(os.path.join(self.app, "data", paths.V1_SHEET), "w").close()
        self.assertEqual(paths.legacy_dir(self.app, data), os.path.join(self.app, "data"))


if __name__ == "__main__":
    unittest.main()
