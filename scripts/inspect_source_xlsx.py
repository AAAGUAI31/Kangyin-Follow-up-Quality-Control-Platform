"""Read XLSX cells with Python's standard library; source files stay unchanged."""
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def workbook(path):
    with zipfile.ZipFile(path) as z:
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            strings = ["".join(n.text or "" for n in item.iter(f"{{{MAIN}}}t"))
                       for item in root.findall(f"{{{MAIN}}}si")]
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets = {r.attrib["Id"]: r.attrib["Target"] for r in rels.findall(f"{{{PKG}}}Relationship")}
        book = ET.fromstring(z.read("xl/workbook.xml"))
        for sheet in book.findall(f"{{{MAIN}}}sheets/{{{MAIN}}}sheet"):
            target = targets[sheet.attrib[f"{{{REL}}}id"]].lstrip("/")
            target = target if target.startswith("xl/") else "xl/" + target
            root = ET.fromstring(z.read(target))
            rows = []
            for row in root.findall(f"{{{MAIN}}}sheetData/{{{MAIN}}}row"):
                values = {}
                for cell in row.findall(f"{{{MAIN}}}c"):
                    ref = cell.attrib.get("r", "")
                    letters = re.match(r"[A-Z]+", ref)
                    if not letters:
                        continue
                    column = 0
                    for letter in letters.group():
                        column = column * 26 + ord(letter) - 64
                    value = cell.find(f"{{{MAIN}}}v")
                    if cell.attrib.get("t") == "inlineStr":
                        text = "".join(n.text or "" for n in cell.iter(f"{{{MAIN}}}t"))
                    elif value is None:
                        text = ""
                    elif cell.attrib.get("t") == "s":
                        text = strings[int(value.text)]
                    else:
                        text = value.text or ""
                    values[column] = text.strip()
                if values:
                    rows.append((int(row.attrib["r"]), values))
            yield sheet.attrib["name"], rows


if __name__ == "__main__":
    for source in sys.argv[1:]:
        print("FILE", Path(source).name)
        for name, rows in workbook(source):
            print("SHEET", name, "ROWS", len(rows), "WIDTH", max((max(v) for _, v in rows), default=0))
            for number, values in rows[:6]:
                print("ROW", number, [(k, v[:60]) for k, v in sorted(values.items()) if v])
