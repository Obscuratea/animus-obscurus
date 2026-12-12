"""The 1.x Excel sheets: read_items() reads a 1.x list (as saved by Animus, Excel or LibreOffice);
write_export() writes the 2.0 library back out in the 1.x columns."""
from __future__ import annotations

import io
import os
import posixpath
import re
import time
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from . import paths

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
SHEET = "xl/worksheets/sheet1.xml"
SST = "xl/sharedStrings.xml"
FIRST_ROW = 3          # rows 1-2 are the link + header
STYLES = {"A": 6, "B": 6, "C": 7, "D": 8, "E": 8, "F": 8, "G": 8, "H": 8, "I": 8, "J": 8}
HEADERS = {"B": "Season / Episode", "C": "Status", "D": "Notes", "E": "Cover URL", "F": "Watch Links",
           "G": "Rating", "H": "Pinned", "I": "Recommended", "J": "Watch With"}
MANGA_HEADERS = {**{k: v for k, v in HEADERS.items() if k not in "IJ"}, "B": "Chapter", "F": "Read Link"}
STATUS_LABELS = {"not started": "Not started", "started": "Started",
                 "on hold": "On hold", "finished": "Finished", "dropped": "Dropped"}
FROM_SHEET = {v.lower(): k for k, v in STATUS_LABELS.items()}
FROM_SHEET.update({"comepleted": "finished", "completed": "finished"})  # the original sheet's spelling
TEMPLATE = os.path.join(paths.APP_ROOT, "template", "Anime Watch List.xlsx")


def clean_rating(v):
    """A 1-10 rating as text, or "" for none."""
    try:
        n = int(float(str(v).strip()))
    except (ValueError, OverflowError):
        return ""
    return str(n) if 1 <= n <= 10 else ""


def _text(node):
    """The text of a shared or inline string: plain <t>, or rich-text runs <r><t>; phonetic hints (<rPh>) are left out."""
    if node is None:
        return ""
    out = []
    for child in node:
        if child.tag == NS + "t":
            out.append(child.text or "")
        elif child.tag == NS + "r":
            out.extend(t.text or "" for t in child.iter(NS + "t"))
    return "".join(out)


def _first_sheet(z):
    """The first worksheet's path in the zip (workbook order), falling back to sheet1.xml."""
    try:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        first = next(wb.iter(NS + "sheet"))
        rid = first.get(REL_NS + "id")
        for r in rels.iter(PKG_REL_NS + "Relationship"):
            if r.get("Id") == rid:
                target = r.get("Target")
                path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
                if path in z.namelist():
                    return path
    except (KeyError, StopIteration, ET.ParseError):
        pass
    return SHEET


def _col_index(col):
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def _col_name(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def read_rows(path_or_bytes):
    """Every row of the first sheet as (row number, {column letter: text}), for columns A-J."""
    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        shared = [_text(si) for si in ET.fromstring(z.read(SST))] if SST in names else []
        sheet = ET.fromstring(z.read(_first_sheet(z)))
    out = []
    n = 0
    for row in sheet.iter(NS + "row"):
        n = int(row.get("r")) if row.get("r") else n + 1
        vals, ci = {}, 0
        for c in row.findall(NS + "c"):
            ref = c.get("r")
            ci = _col_index(re.match(r"[A-Z]+", ref).group()) if ref else ci + 1
            col = _col_name(ci)
            if col not in STYLES:
                continue
            t = c.get("t")
            if t == "inlineStr":
                vals[col] = _text(c.find(NS + "is"))
                continue
            v = c.find(NS + "v")
            if v is None or v.text is None:
                continue
            if t == "s":
                i = int(v.text)
                vals[col] = shared[i] if 0 <= i < len(shared) else ""
            else:
                vals[col] = v.text
        out.append((n, vals))
    return out


def read_items(path):
    """The 1.x reader: one dict per named row from row 3 on (1.x read_items, plus Excel/LibreOffice variants)."""
    items = []
    for n, vals in read_rows(path):
        if n < FIRST_ROW:
            continue
        name = vals.get("A", "").strip()
        if not name:
            continue
        prog = vals.get("B", "").strip()
        if re.fullmatch(r"0(\.0+)?", prog):
            prog = ""
        # Legacy "x" (or blank) meant "not finished": started if there is progress.
        status = FROM_SHEET.get(vals.get("C", "").strip().lower(), "started" if prog else "not started")
        items.append({
            "name": name,
            "progress": prog,
            "status": status,
            "notes": vals.get("D", "").strip(),
            "cover": vals.get("E", "").strip(),
            "links": vals.get("F", "").strip(),
            "rating": clean_rating(vals.get("G", "")),
            "pinned": vals.get("H", "").strip().lower() == "yes",
            "rec": vals.get("I", "").strip().lower() == "yes",
            "with": vals.get("J", "").strip(),
        })
    return items


# ---- Writing (1.x write_items, into a fresh copy of the template)

def _cell(ref, col, text):
    s = STYLES[col]
    if text == "":
        return f'<c r="{ref}" s="{s}"/>'
    return (f'<c r="{ref}" s="{s}" t="inlineStr"><is>'
            f'<t xml:space="preserve">{escape(text)}</t></is></c>')


def _rows_xml(items):
    rows = []
    for i, it in enumerate(items):
        r = FIRST_ROW + i
        b = f'<c r="B{r}" s="6"><v>0</v></c>' if not it["progress"] else _cell(f"B{r}", "B", it["progress"])
        rows.append(
            f'<row r="{r}">{_cell(f"A{r}", "A", it["name"])}{b}'
            f'{_cell(f"C{r}", "C", STATUS_LABELS[it["status"]])}{_cell(f"D{r}", "D", it["notes"])}'
            f'{_cell(f"E{r}", "E", it["cover"])}{_cell(f"F{r}", "F", it["links"])}'
            f'{_cell(f"G{r}", "G", it["rating"])}{_cell(f"H{r}", "H", "yes" if it["pinned"] else "")}'
            f'{_cell(f"I{r}", "I", "yes" if it["rec"] else "")}{_cell(f"J{r}", "J", it["with"])}</row>')
    return "".join(rows)


BLANK_FILES = {
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
    '</Types>',
    "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
    '</Relationships>',
    "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
    "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
    '</Relationships>',
    "xl/sharedStrings.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="1" uniqueCount="1"><si><t>NAME</t></si></sst>',
    SHEET: '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
    '<row r="1"/><row r="2"><c r="A2" t="s"><v>0</v></c></row></sheetData></worksheet>',
}


def items_to_xlsx(items, headers=None, template=None):
    """A workbook (bytes) holding `items` in the 1.x layout, built on the 1.x template when it is there."""
    template = TEMPLATE if template is None else template
    if template and os.path.exists(template):
        with open(template, "rb") as f:
            base = f.read()
    else:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in BLANK_FILES.items():
                z.writestr(name, text)
        base = buf.getvalue()
    rows = _rows_xml(items)
    last = FIRST_ROW + max(len(items), 1) - 1
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base)) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as w:
        sheet = _first_sheet(z)
        for info in z.infolist():
            data = z.read(info.filename)
            if info.filename == sheet:
                xml = data.decode("utf-8")
                m = re.search(r"<sheetData>(.*?)(?=<row r=\"3\"|</sheetData>)", xml, re.S)
                head = m.group(1) if m else ""
                for col, label in (headers or HEADERS).items():
                    new = f'<c r="{col}2" s="4" t="inlineStr"><is><t>{escape(label)}</t></is></c>'
                    head, hit = re.subn(rf'<c r="{col}2"[^>]*?(?:/>|>.*?</c>)', new, head, count=1, flags=re.S)
                    if not hit:   # the blank workbook has no header cells to replace
                        head = head.replace("</row>", new + "</row>", 1) if '<row r="2"' in head else head
                xml = re.sub(r"<sheetData>.*</sheetData>|<sheetData/>",
                             lambda _m: "<sheetData>" + head + rows + "</sheetData>", xml, count=1, flags=re.S)
                xml = re.sub(r'(<dataValidation [^>]*sqref=")C3:C\d+', rf"\g<1>C3:C{max(last, 1000)}", xml)
                xml = re.sub(r"(<formula1>).*?(</formula1>)",
                             "\\g<1>&quot;" + ",".join(STATUS_LABELS.values()) + "&quot;\\g<2>", xml)
                data = xml.encode("utf-8")
            w.writestr(info, data)
    return out.getvalue()


# ---- Export: the 2.0 library as a 1.x sheet

def _status_label(show, entries, media):
    """The 1.x status for a show, from design.md § Status rules (watching/caught → Started, plan/upcoming → Not started)."""
    if show["override"] == "hold":
        return "on hold"
    if show["override"] == "dropped":
        return "dropped"
    if show["override"] == "finished":
        return "finished"
    counted = [e for e in entries if e["counted"]]
    if not any(e["watched"] for e in counted):
        return "not started"
    for e in counted:
        r = _released(e, media)
        if r is None:
            if e["watched"]:
                return "started"
            continue
        if e["watched"] < r:
            return "started"
    if any(e["media_id"] in media and (media[e["media_id"]]["next_ep"] is not None or _released(e, media) is None)
           for e in counted):
        return "started"   # caught up with something still airing
    return "finished"


def _released(e, media):
    m = media.get(e["media_id"])
    if m is None:
        return None
    if m["type"] == "MANGA":
        return m["chapters"] if m["status"] == "FINISHED" else None
    return m["released"]


def _progress_text(show, entries):
    if show["type"] == "manga":
        w = max((e["watched"] for e in entries), default=0)
        return str(w) if w else ""
    seasons = [e for e in entries if e["kind"] == "season" and e["season"]]
    best = None
    for e in seasons:
        if e["watched"] > 0 and (best is None or e["season"] > best):
            best = e["season"]
    if best is not None:
        eps = sum(e["watched"] for e in seasons if e["season"] == best)
        return f"S{best} E{eps}"
    if not seasons and any(e["kind"] == "movie" for e in entries):
        return "Movie"
    return ""


def _links_text(show, entries):
    if show["type"] == "manga":
        return next((e["link"] for e in entries if e["link"]), "")
    out = {}
    for e in entries:
        if not e["link"]:
            continue
        key = e["season"] if e["kind"] == "season" and e["season"] else 1
        out.setdefault(key, e["link"])
    return "; ".join(f"{k}={v}" for k, v in sorted(out.items()))


def export_items(c, type):
    """The shows of one type as 1.x sheet rows (one per show)."""
    shows = c.execute("SELECT * FROM shows WHERE type = ? ORDER BY id", (type,)).fetchall()
    rows = c.execute("SELECT e.* FROM entries e JOIN shows s ON s.id = e.show_id WHERE s.type = ? "
                     "ORDER BY e.show_id, e.position", (type,)).fetchall()
    by_show = {}
    for e in rows:
        by_show.setdefault(e["show_id"], []).append(e)
    ids = {e["media_id"] for e in rows if e["media_id"] is not None}
    media = {}
    ids = list(ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for m in c.execute(f"SELECT * FROM media WHERE id IN ({','.join('?' * len(chunk))})", chunk):
            media[m["id"]] = m
    items = []
    for s in shows:
        ents = by_show.get(s["id"], [])
        items.append({"name": s["title"], "progress": _progress_text(s, ents),
                      "status": _status_label(s, ents, media), "notes": s["notes"] or "",
                      "cover": s["cover_url"] or "", "links": _links_text(s, ents),
                      "rating": clean_rating(s["rating"] if s["rating"] is not None else ""),
                      "pinned": bool(s["pinned"]), "rec": bool(s["rec"]) and type == "anime",
                      "with": (s["with_who"] or "") if type == "anime" else ""})
    return items


def write_export(type, c=None):
    """The library of one type ('anime' | 'manga') as a 1.x-style .xlsx (bytes)."""
    from . import db
    c = c or db.conn()
    items = export_items(c, type)
    return items_to_xlsx(items, MANGA_HEADERS if type == "manga" else HEADERS)


def export_name(type):
    return f"{'Manga List' if type == 'manga' else 'Anime Watch List'} {time.strftime('%Y-%m-%d')}.xlsx"
