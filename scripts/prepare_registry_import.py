"""Stage a strict, minimal registry import from the two supplied XLSX files."""
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from inspect_source_xlsx import workbook


def site_key(community, station):
    value = re.sub(r"\s+", "", station or "")
    value = value.replace("有离心机", "").replace("中心本部", "本部")
    value = value.removesuffix("站")
    value = value.replace("里厍", "里库")
    return community.strip(), value


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main(staff_path, patient_path, output_path):
    staff_sheets = list(workbook(staff_path))
    patient_sheets = list(workbook(patient_path))
    sites = {}
    area = ""
    for row_no, cells in staff_sheets[0][1][1:]:
        area = cells.get(1) or area
        station = cells.get(2, "").strip()
        if not station:
            continue
        key = site_key(area, station)
        if key in sites:
            raise ValueError(f"重复站点：{key}")
        doctors = [x.strip() for x in re.split(r"[+＋]", cells.get(3, "")) if x.strip()]
        nurses = [x.strip() for x in re.split(r"[+＋]", cells.get(5, "")) if x.strip()]
        if not doctors or not nurses:
            raise ValueError(f"医护配置缺失：{key}，第 {row_no} 行")
        sites[key] = {"area": area, "station": station, "doctors": doctors,
                      "nurses": nurses, "patients": [], "prefixes": set()}

    ignored = Counter()
    for sheet_name, rows in patient_sheets:
        if not rows or rows[0][1].get(1) != "患者编号":
            continue
        area = station = ""
        for row_no, cells in rows[1:]:
            code = cells.get(1, "").strip()
            if not (code.isdigit() and len(code) == 5):
                if code or cells.get(4):
                    ignored["headers_or_notes"] += 1
                continue
            area = cells.get(2) or area
            station = cells.get(3) or station
            if area != sheet_name:
                raise ValueError(f"社区与工作表不符：{sheet_name} 第 {row_no} 行")
            key = site_key(area, station)
            if key not in sites:
                raise ValueError(f"患者站点无法匹配医护配置：{sheet_name} 第 {row_no} 行 {station}")
            name = cells.get(4, "").strip()
            if not name:
                raise ValueError(f"患者姓名缺失：{sheet_name} 第 {row_no} 行，编号 {code}")
            site = sites[key]
            site.setdefault("patient_station", station)
            site["patients"].append({"code": code, "name": name, "sex": cells.get(6) or None})
            site["prefixes"].add(code[:3])

    site_counts = Counter(code for site in sites.values() for code in {p["code"] for p in site["patients"]})
    identity = {}
    for site in sites.values():
        for patient in site["patients"]:
            previous = identity.setdefault(patient["code"], patient.copy())
            if previous["name"] != patient["name"] or (previous["sex"] and patient["sex"] and previous["sex"] != patient["sex"]):
                raise ValueError(f"跨站患者身份冲突：{patient['code']}")
            previous["sex"] = previous["sex"] or patient["sex"]
    for key, site in sites.items():
        # Infer the site from its local registry, excluding shared cross-site codes.
        unique_prefixes = {p["code"][:3] for p in site["patients"]
                           if site_counts[p["code"]] == 1}
        if unique_prefixes:
            site["prefixes"] = unique_prefixes
        if not site["patients"] or len(site["prefixes"]) != 1:
            raise ValueError(f"站点患者缺失或编号前缀不一致：{key}")
        site["code"] = "S" + next(iter(site.pop("prefixes")))
        site["name"] = f"{site['area']}·{site['patient_station']}"
    if len({s["code"] for s in sites.values()}) != len(sites):
        raise ValueError("无法唯一确定服务站编号，请核对跨站患者来源")
    payload = {"sources": {"staff_sha256": file_hash(staff_path),
                            "patients_sha256": file_hash(patient_path)},
               "sites": sorted(sites.values(), key=lambda item: item["code"]),
               "ignored_non_patient_rows": sum(ignored.values())}
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"sites": len(payload["sites"]),
                      "doctors": sum(len(s["doctors"]) for s in payload["sites"]),
                      "nurses": sum(len(s["nurses"]) for s in payload["sites"]),
                      "patients": sum(len(s["patients"]) for s in payload["sites"]),
                      "ignored_non_patient_rows": payload["ignored_non_patient_rows"]}))


if __name__ == "__main__":
    main(*sys.argv[1:4])
