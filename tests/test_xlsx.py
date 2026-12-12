from __future__ import annotations

import importlib.util
import io
import shutil
from contextlib import redirect_stdout
import os
import tempfile
import unittest

from animus import db, migrate, xlsx
from tests.v1_helpers import DEV, SHEETS

_spec = importlib.util.spec_from_file_location("make_sheets", os.path.join(os.path.dirname(SHEETS), "make_sheets.py"))
make_sheets = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_sheets)
KEYS = ("name", "progress", "status", "notes", "cover", "links", "rating", "pinned", "rec", "with")


def as_tuples(items):
    return [tuple(it[k] for k in KEYS) for it in items]


class ExcelVariants(unittest.TestCase):
    def test_excel_variants(self):
        for name, want in (("excel.xlsx", make_sheets.EXPECTED), ("libreoffice.xlsx", make_sheets.EXPECTED),
                           ("inline-only.xlsx", make_sheets.EXPECTED[:1])):
            with self.subTest(sheet=name):
                self.assertEqual(as_tuples(xlsx.read_items(os.path.join(SHEETS, name))), want)

    def test_dev_sheet(self):
        items = xlsx.read_items(os.path.join(DEV, "Anime Watch List.xlsx"))
        self.assertEqual(len(items), 18)
        frieren = next(i for i in items if i["name"] == "Frieren: Beyond Journey's End")
        self.assertEqual((frieren["progress"], frieren["status"], frieren["rating"], frieren["pinned"], frieren["rec"]),
                         ("S1 E14", "started", "10", True, True))
        self.assertEqual(xlsx.read_items(os.path.join(DEV, "Manga List.xlsx")), [])

    def test_roundtrip_writer(self):
        rows = [{"name": "A & B <x>", "progress": "S2 E3", "status": "on hold", "notes": "  keep  ", "cover": "",
                 "links": "1=https://x/{ep}", "rating": "7", "pinned": True, "rec": False, "with": "Sam"},
                {"name": "Movie one", "progress": "", "status": "dropped", "notes": "", "cover": "https://c", "links": "",
                 "rating": "", "pinned": False, "rec": True, "with": ""}]
        for template in (None, ""):   # the 1.x template, and the built-in blank workbook
            with self.subTest(template=template):
                back = xlsx.read_items(__import__("io").BytesIO(xlsx.items_to_xlsx(rows, template=template)))
                self.assertEqual(back[0]["name"], "A & B <x>")
                self.assertEqual(back[0]["notes"], "keep")
                self.assertEqual([(r["progress"], r["status"], r["pinned"], r["rec"]) for r in back],
                                 [("S2 E3", "on hold", True, False), ("", "dropped", False, True)])


class Export(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.open_db(os.path.join(self.tmp.name, "animus.db"))
        src = os.path.join(self.tmp.name, "v1")
        shutil.copytree(DEV, src)
        with redirect_stdout(io.StringIO()):
            rep = migrate.migrate(src, data_dir=None, rename=False)
        self.assertTrue(rep["ok"], rep)

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def test_export_xlsx(self):
        import io
        data = xlsx.write_export("anime")
        rows = xlsx.read_items(io.BytesIO(data))
        titles = [r[0] for r in db.conn().execute("SELECT title FROM shows WHERE type = 'anime' ORDER BY id")]
        self.assertEqual([r["name"] for r in rows], titles)
        self.assertEqual(len(rows), 17)
        by = {r["name"]: r for r in rows}
        self.assertEqual(by["Frieren: Beyond Journey's End"],
                         {"name": "Frieren: Beyond Journey's End", "progress": "S1 E14", "status": "started",
                          "notes": "Slow, gentle, gorgeous. Best watched one episode at a time.", "cover": "", "links": "",
                          "rating": "10", "pinned": True, "rec": True, "with": ""})
        self.assertEqual((by["Cowboy Bebop"]["progress"], by["Cowboy Bebop"]["status"]), ("S1 E26", "finished"))
        self.assertEqual((by["Your Name."]["progress"], by["Your Name."]["status"], by["Your Name."]["with"]),
                         ("Movie", "finished", "Alex"))
        self.assertEqual(by["Steins;Gate"]["status"], "on hold")
        self.assertEqual(by["Demon Slayer: Kimetsu no Yaiba"]["status"], "dropped")
        self.assertEqual((by["Spy x Family"]["progress"], by["Spy x Family"]["status"]), ("", "not started"))
        manga = xlsx.read_items(io.BytesIO(xlsx.write_export("manga")))
        self.assertEqual(manga, [])


if __name__ == "__main__":
    unittest.main()
