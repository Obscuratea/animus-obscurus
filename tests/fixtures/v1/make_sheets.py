"""Writes the sheet fixtures in sheets/ (run by hand: python3 tests/fixtures/v1/make_sheets.py).
Each sheet copies how a program other than Animus saves a 1.x list; EXPECTED holds the rows every one must give."""
from __future__ import annotations

import os
import zipfile

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sheets")
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

# name, progress, status, notes, cover, links, rating, pinned, rec, with  (as read_items returns them)
EXPECTED = [
    ("Cowboy Bebop", "S1 E26", "finished", "Space jazz", "", "", "9", False, True, ""),
    ("Steins;Gate", "S1 E9", "started", "", "", "1=https://site/sg-{ep}", "", False, False, "Sam"),   # legacy "x"
    ("Death Note", "", "not started", "", "", "", "", False, False, ""),                              # progress 0
    ("Mob Psycho 100", "", "not started", "", "", "", "", False, False, ""),                          # progress 0.0, blank status
    ("Violet Evergarden", "S1 E13", "finished", "", "", "", "8", False, True, "Alex, Sam"),           # "comepleted"
    ("ONE PIECE", "S1 E33", "started", "", "", "", "7", False, False, ""),                            # blank status, progress
    ("86", "", "not started", "Numeric name", "", "", "", False, False, ""),                          # numeric name cell
]

CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/></Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>')


def workbook(sheet_target, rid="rId7"):
    wb = (f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>'
          f'<sheet name="Anime" sheetId="1" r:id="{rid}"/></sheets></workbook>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="{sheet_target}"/>'
            '</Relationships>')
    return wb, rels


def excel():
    """Excel: every text a shared string, numbers as numeric cells, extra columns K+, blank rows between."""
    sst = ["https://fmhy.net/video#anime-streaming", "NAME", "Season / Episode", "Status", "Cowboy Bebop", "S1 E26", "Finished",
           "Space jazz", "Steins;Gate", "S1 E9", "x", "1=https://site/sg-{ep}", "Sam", "Death Note", "Not started",
           "Mob Psycho 100", "Violet Evergarden", "S1 E13", "comepleted", "yes", "Alex, Sam", "ONE PIECE", "S1 E33",
           "extra column", "Numeric name"]
    s = {t: i for i, t in enumerate(sst)}

    def ss(ref, text):
        return f'<c r="{ref}" t="s"><v>{s[text]}</v></c>'

    def num(ref, v):
        return f'<c r="{ref}"><v>{v}</v></c>'

    rows = [
        f'<row r="1">{ss("A1", "https://fmhy.net/video#anime-streaming")}</row>',
        f'<row r="2">{ss("A2", "NAME")}{ss("B2", "Season / Episode")}{ss("C2", "Status")}</row>',
        f'<row r="3">{ss("A3", "Cowboy Bebop")}{ss("B3", "S1 E26")}{ss("C3", "Finished")}{ss("D3", "Space jazz")}'
        f'{num("G3", 9)}{ss("I3", "yes")}{ss("K3", "extra column")}{num("L3", 42)}</row>',
        '<row r="4"/>',   # an empty row Excel keeps after a deleted line
        f'<row r="5">{ss("A5", "Steins;Gate")}{ss("B5", "S1 E9")}{ss("C5", "x")}{ss("F5", "1=https://site/sg-{ep}")}{ss("J5", "Sam")}</row>',
        f'<row r="6">{ss("A6", "Death Note")}{num("B6", 0)}{ss("C6", "Not started")}</row>',
        f'<row r="7"><c r="A7" s="3"/><c r="B7" s="3"/></row>',   # styled but empty
        f'<row r="9">{ss("A9", "Mob Psycho 100")}{num("B9", "0.0")}<c r="C9"/></row>',
        f'<row r="10">{ss("A10", "Violet Evergarden")}{ss("B10", "S1 E13")}{ss("C10", "comepleted")}{num("G10", "8.0")}'
        f'{ss("I10", "yes")}{ss("J10", "Alex, Sam")}</row>',
        f'<row r="11">{ss("A11", "ONE PIECE")}{ss("B11", "S1 E33")}{num("G11", 7)}{ss("M11", "extra column")}</row>',
        f'<row r="12">{num("A12", 86)}{num("B12", 0)}{ss("D12", "Numeric name")}</row>',
        f'<row r="40">{ss("K40", "extra column")}</row>',   # far below: something only in an extra column
    ]
    sheet = f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{MAIN}"><sheetData>{"".join(rows)}</sheetData></worksheet>'
    sst_xml = (f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{MAIN}" count="{len(sst)}" uniqueCount="{len(sst)}">'
               + "".join(f"<si><t>{t.replace('&', '&amp;')}</t></si>" for t in sst) + "</sst>")
    wb, rels = workbook("worksheets/sheet1.xml")
    return {"[Content_Types].xml": CT, "_rels/.rels": RELS, "xl/workbook.xml": wb, "xl/_rels/workbook.xml.rels": rels,
            "xl/sharedStrings.xml": sst_xml, "xl/worksheets/sheet1.xml": sheet}


def libreoffice():
    """LibreOffice: rich-text runs in shared strings (with Japanese reading hints), inline strings mixed in,
    the sheet file not named sheet1.xml, and cells written without an r= reference."""
    def si(*runs, rph=None):
        body = "".join(f'<r><rPr><b val="true"/></rPr><t xml:space="preserve">{t}</t></r>' for t in runs)
        if rph:
            body += f'<rPh sb="0" eb="1"><t>{rph}</t></rPh>'
        return f"<si>{body}</si>"

    sst = [si("NAME"), si("Cowboy ", "Bebop"), si("S1 E26"), si("Finished"), si("Space ", "jazz"),
           si("Steins;", "Gate", rph="シュタインズ"), si("x"), si("Violet Evergarden"), si("comepleted"), si("yes")]

    def ss(ref, i):
        return f'<c r="{ref}" s="2" t="s"><v>{i}</v></c>'

    def inl(ref, text):
        return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'

    rows = [
        '<row r="1"><c r="A1" t="inlineStr"><is><t>https://fmhy.net/video#anime-streaming</t></is></c></row>',
        f'<row r="2">{ss("A2", 0)}</row>',
        f'<row r="3">{ss("A3", 1)}{ss("B3", 2)}{ss("C3", 3)}{ss("D3", 4)}<c r="G3" s="1" t="n"><v>9</v></c>{ss("I3", 9)}</row>',
        # no r= on cells: the reader counts columns
        '<row r="5"><c s="2" t="s"><v>5</v></c>'
        '<c t="inlineStr"><is><t>S1 E9</t></is></c><c s="2" t="s"><v>6</v></c>'
        '<c/><c/><c t="inlineStr"><is><r><t>1=https://site/</t></r><r><t>sg-{ep}</t></r></is></c><c/><c/><c/>'
        '<c t="inlineStr"><is><t>Sam</t></is></c></row>',
        f'<row r="6">{inl("A6", "Death Note")}<c r="B6" t="n"><v>0</v></c>{inl("C6", "Not started")}</row>',
        f'<row r="8">{inl("A8", "Mob Psycho 100")}<c r="B8"><v>0.0</v></c></row>',
        f'<row r="9">{ss("A9", 7)}{inl("B9", "S1 E13")}{ss("C9", 8)}<c r="G9"><v>8</v></c>{ss("I9", 9)}'
        f'{inl("J9", "Alex, Sam")}</row>',
        f'<row r="10">{inl("A10", "ONE PIECE")}{inl("B10", "S1 E33")}<c r="C10" t="inlineStr"><is><t></t></is></c>'
        f'<c r="G10" t="str"><v>7</v></c></row>',
        f'<row r="11"><c r="A11" t="n"><v>86</v></c>{inl("D11", "Numeric name")}</row>',
    ]
    sheet = (f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{MAIN}"><sheetData>{"".join(rows)}'
             '</sheetData></worksheet>')
    sst_xml = f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{MAIN}">' + "".join(sst) + "</sst>"
    wb, rels = workbook("worksheets/sheet_anime.xml", "rId3")
    return {"[Content_Types].xml": CT, "_rels/.rels": RELS, "xl/workbook.xml": wb, "xl/_rels/workbook.xml.rels": rels,
            "xl/sharedStrings.xml": sst_xml, "xl/worksheets/sheet_anime.xml": sheet}


def no_shared_strings():
    """A sheet with inline strings only and no sharedStrings.xml at all (some exporters do this)."""
    def inl(ref, text):
        return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'
    rows = ['<row r="2">' + inl("A2", "NAME") + "</row>",
            "<row r=\"3\">" + inl("A3", "Cowboy Bebop") + inl("B3", "S1 E26") + inl("C3", "Finished") + inl("D3", "Space jazz")
            + inl("G3", "9") + inl("I3", "yes") + "</row>"]
    sheet = f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{MAIN}"><sheetData>{"".join(rows)}</sheetData></worksheet>'
    wb, rels = workbook("worksheets/sheet1.xml")
    rels = rels.replace('<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>', "")
    return {"[Content_Types].xml": CT, "_rels/.rels": RELS, "xl/workbook.xml": wb, "xl/_rels/workbook.xml.rels": rels,
            "xl/worksheets/sheet1.xml": sheet}


def write(name, files):
    os.makedirs(HERE, exist_ok=True)
    with zipfile.ZipFile(os.path.join(HERE, name), "w", zipfile.ZIP_DEFLATED) as z:
        for n, text in files.items():
            info = zipfile.ZipInfo(n, date_time=(2026, 12, 12, 0, 0, 0))
            z.writestr(info, text)


if __name__ == "__main__":
    write("excel.xlsx", excel())
    write("libreoffice.xlsx", libreoffice())
    write("inline-only.xlsx", no_shared_strings())
