"""Summarize source workbook structure without printing patient identifiers."""
import json
import sys
from collections import Counter
from pathlib import Path

from inspect_source_xlsx import workbook

people_book, patient_book = sys.argv[1:3]
staff_sheets = list(workbook(people_book))
patient_sheets = list(workbook(patient_book))

staff_rows = []
community = ""
for row_no, cells in staff_sheets[0][1][1:]:
    community = cells.get(1) or community
    if not cells.get(2):
        continue
    staff_rows.append({"row": row_no, "community": community, "station": cells.get(2),
                       "doctor": cells.get(3), "doctor_title": cells.get(4),
                       "nurse": cells.get(5), "nurse_title": cells.get(6)})

patient_summary = []
for sheet, rows in patient_sheets:
    if not rows or rows[0][1].get(1) != "患者编号":
        continue
    community = station = ""
    sites = Counter()
    missing = Counter()
    for _, cells in rows[1:]:
        if not cells.get(1) and not cells.get(4):
            continue
        community = cells.get(2) or community
        station = cells.get(3) or station
        sites[(community, station)] += 1
        for col, name in [(1, "code"), (4, "name"), (5, "id_number")]:
            if not cells.get(col):
                missing[name] += 1
    patient_summary.append({"sheet": sheet, "rows": sum(sites.values()),
                            "sites": [{"community": c, "station": s, "rows": n}
                                      for (c, s), n in sites.items()],
                            "missing": dict(missing)})

result = {"staff_rows": staff_rows, "patient_sheets": patient_summary}
details = []
for sheet, rows in patient_sheets:
    if not rows or rows[0][1].get(1) != "患者编号":
        continue
    changes = []
    non_codes = []
    last_site = ""
    for row_no, cells in rows[1:]:
        if cells.get(3) and cells.get(3) != last_site:
            changes.append({"row": row_no, "community": cells.get(2), "station": cells.get(3), "code": cells.get(1)})
            last_site = cells.get(3)
        code = cells.get(1, "")
        if (code or cells.get(4)) and not (code.isdigit() and len(code) == 5):
            non_codes.append({"row": row_no, "code": code, "name_present": bool(cells.get(4)),
                              "community": cells.get(2), "station": cells.get(3)})
    details.append({"sheet": sheet, "changes": changes, "non_codes": non_codes})
result["details"] = details
out = Path("data/import_source_analysis.json")
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(out)
