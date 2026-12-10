# -*- coding: utf-8 -*-
"""Fix invalid INN checksums and fss29 amounts in course datasets."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


def inn10_checksum(nine: str) -> str:
    weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    total = sum(int(nine[i]) * weights[i] for i in range(9))
    return str((total % 11) % 10)


def inn12_checksum(ten: str) -> str:
    w1 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    w2 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    n11 = str((sum(int(ten[i]) * w1[i] for i in range(10)) % 11) % 10)
    eleven = ten + n11
    n12 = str((sum(int(eleven[i]) * w2[i] for i in range(11)) % 11) % 10)
    return n11 + n12


def fix_inn(inn: str) -> str:
    if len(inn) == 10:
        return inn[:9] + inn10_checksum(inn[:9])
    if len(inn) == 12:
        return inn[:10] + inn12_checksum(inn[:10])
    return inn


def promille(salary: int, p: int) -> int:
    return round(salary * p / 1000)


def fix_dataset(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    notes: list[str] = []

    def repl_inn(m: re.Match[str]) -> str:
        old = m.group(1)
        new = fix_inn(old)
        if old != new:
            notes.append(f"inn {old} -> {new}")
        return f"<inn>{new}</inn>"

    text = re.sub(r"<inn>(\d+)</inn>", repl_inn, text)

    org_block = re.search(r"<organization>(.*?)</organization>", text, re.S)
    if org_block:
        block = org_block.group(1)
        inn_m = re.search(r"<inn>(\d{10})</inn>", block)
        if inn_m:
            new_kpp = inn_m.group(1)[:4] + "01001"
            block2, n = re.subn(r"<kpp>\d+</kpp>", f"<kpp>{new_kpp}</kpp>", block, count=1)
            if n and block2 != block:
                notes.append(f"kpp -> {new_kpp}")
                text = text[: org_block.start(1)] + block2 + text[org_block.end(1) :]

    salaries = [int(x) for x in re.findall(r"<salary>(\d+)</salary>", text)]
    if salaries:
        fss_amount = sum(promille(s, 29) for s in salaries)
        text2, n = re.subn(r"<fss29>\d+</fss29>", f"<fss29>{fss_amount}</fss29>", text, count=1)
        if n:
            old = re.search(r"<fss29>(\d+)</fss29>", text)
            if old and old.group(1) != str(fss_amount):
                notes.append(f"fss29 {old.group(1)} -> {fss_amount}")
            text = text2

    # Align tax office code with org INN prefix when possible.
    org_inn = re.search(r"<organization>.*?<inn>(\d{10})</inn>", text, re.S)
    if org_inn:
        prefix = org_inn.group(1)[:4]
        text2, n = re.subn(
            r"(<organization>.*?)<taxOfficeCode>\d+</taxOfficeCode>",
            rf"\1<taxOfficeCode>{prefix}</taxOfficeCode>",
            text,
            count=1,
            flags=re.S,
        )
        if n and text2 != text:
            notes.append(f"taxOfficeCode -> {prefix}")
            text = text2

    path.write_text(text, encoding="utf-8")

    report = path.with_name("report_fill.json")
    if report.exists():
        data = json.loads(report.read_text(encoding="utf-8"))
        fields = data.get("placeholders") or data.get("fields") or data
        changed = False
        org_inn_m = re.search(r"<organization>.*?<inn>(\d+)</inn>.*?</organization>", text, re.S)
        org_kpp_m = re.search(r"<organization>.*?<kpp>(\d+)</kpp>.*?</organization>", text, re.S)
        fss_reg_m = re.search(r"<organization>.*?<fss>(\d+)</fss>.*?</organization>", text, re.S)
        updates = {}
        if org_inn_m:
            updates["ORG_INN"] = org_inn_m.group(1)
        if org_kpp_m:
            updates["ORG_KPP"] = org_kpp_m.group(1)
        if fss_reg_m:
            updates["ORG_FSS"] = fss_reg_m.group(1)
        for key, new_val in updates.items():
            if key not in fields:
                continue
            val = fields[key]
            if isinstance(val, dict):
                if str(val.get("value")) != str(new_val):
                    val["value"] = new_val
                    changed = True
            elif str(val) != str(new_val):
                fields[key] = new_val
                changed = True
        if changed:
            report.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            notes.append("report_fill.json updated")

    return notes


def main() -> None:
    paths = sorted(DATA.glob("*/dataset.xml"))
    for path in paths:
        notes = fix_dataset(path)
        print(f"{path.parent.name}: " + ("; ".join(notes) if notes else "ok"))


if __name__ == "__main__":
    main()
