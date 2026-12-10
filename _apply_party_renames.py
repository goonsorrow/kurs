# -*- coding: utf-8 -*-
"""Apply diverse counterparty names to all datasets + theme sources + refill assigned docx."""
from __future__ import annotations

import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from _party_renames import RENAMES

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


def patch_xml(path: Path, parties: dict) -> int:
    text = path.read_text(encoding="utf-8")
    changed = 0
    for pid, new_name in parties.items():
        pattern = (
            rf'(<party id="{re.escape(pid)}"[^>]*>\s*'
            rf"<name>)[^<]*(</name>\s*<fullName>)[^<]*(</fullName>)"
        )

        def repl(m, name=new_name):
            nonlocal changed
            changed += 1
            return f"{m.group(1)}{name}{m.group(2)}{name}{m.group(3)}"

        text, n = re.subn(pattern, repl, text, count=1, flags=re.S)
        if n == 0:
            print(f"  WARN: {path.parent.name}: party {pid} not found")
    path.write_text(text, encoding="utf-8")
    return changed


def patch_report(path: Path, caps: dict) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    ph = data["placeholders"]
    ph["CAP_MATERIAL_SUPPLIER"]["value"] = caps["mat"]
    ph["CAP_GOODS_SUPPLIER"]["value"] = caps["goods"]
    ph["CAP_BUYER"]["value"] = caps["buyer"]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def org_name(dataset_xml: Path) -> str:
    root = ET.fromstring(dataset_xml.read_text(encoding="utf-8"))
    return root.findtext("organization/name")


def patch_theme_file(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    # Replace caps + parties blocks by matching "name": "Org" nearby is hard;
    # instead replace each old party string globally if unique enough via RENAMES values only
    # for source sync we rebuild parties from RENAMES by org name occurrence.
    for org, pack in RENAMES.items():
        # caps line
        caps = pack["caps"]
        caps_re = re.compile(
            rf'("name": "{re.escape(org)}"[\s\S]*?"caps": \{{)[^}}]+(\}})',
            re.M,
        )
        caps_new = f'"mat": "{caps["mat"]}", "goods": "{caps["goods"]}", "buyer": "{caps["buyer"]}"'
        text2, n = caps_re.subn(rf"\1{caps_new}\2", text, count=1)
        if n:
            text = text2
        # parties block: from "parties": { to matching closing before next top-level key
        parties_re = re.compile(
            rf'("name": "{re.escape(org)}"[\s\S]*?"parties": \{{)([\s\S]*?)(\n        \}},\n    \}})',
            re.M,
        )
        body = ",\n".join(f'            "{k}": "{v}"' for k, v in pack["parties"].items())
        text2, n = parties_re.subn(rf"\1\n{body},\n        \3", text, count=1)
        # The replacement above is fragile; do a simpler parties-only replace
    # Simpler approach: for each known old->new pair replace in file
    # We don't know old names reliably after first run; rewrite parties via per-org python edit later.
    path.write_text(text, encoding="utf-8")


def sync_themes_in_generate() -> None:
    """Override theme parties/caps at import time is better — patch _gen_datasets generate()."""
    gen = ROOT / "_gen_datasets.py"
    text = gen.read_text(encoding="utf-8")
    marker = "from _themes_11_20 import EXTRA_NAME_POOLS, EXTRA_THEMES"
    inject = (
        "from _themes_11_20 import EXTRA_NAME_POOLS, EXTRA_THEMES\n"
        "from _party_renames import RENAMES"
    )
    if "from _party_renames import RENAMES" not in text:
        text = text.replace(marker, inject)
    hook = "    theme = THEMES[idx - 1]\n    names = pick_names(idx - 1)"
    hook_new = (
        "    theme = THEMES[idx - 1]\n"
        "    if theme[\"name\"] in RENAMES:\n"
        "        theme = {**theme, **RENAMES[theme[\"name\"]]}\n"
        "    names = pick_names(idx - 1)"
    )
    if 'if theme["name"] in RENAMES:' not in text:
        text = text.replace(hook, hook_new)
    gen.write_text(text, encoding="utf-8")


def main():
    sync_themes_in_generate()
    assigned_docx = []
    for folder in sorted(DATA.iterdir()):
        if not folder.is_dir():
            continue
        xml_path = folder / "dataset.xml"
        if not xml_path.exists():
            continue
        org = org_name(xml_path)
        if org not in RENAMES:
            print(f"skip {folder.name}: unknown org {org}")
            continue
        pack = RENAMES[org]
        n = patch_xml(xml_path, pack["parties"])
        rf = folder / "report_fill.json"
        if rf.exists():
            patch_report(rf, pack["caps"])
        print(f"{folder.name}: {org} parties={n}")
        docx = list(folder.glob("Курсовая_*.docx"))
        if docx and rf.exists():
            assigned_docx.append((rf, docx[0]))

    # refill assigned courseworks
    import subprocess
    import sys

    for rf, out in assigned_docx:
        target = out
        try:
            subprocess.run(
                [sys.executable, str(ROOT / "fill_report.py"), "--json", str(rf), "--output", str(target)],
                check=True,
            )
        except subprocess.CalledProcessError:
            target = out.with_name(out.stem + "_new.docx")
            subprocess.run(
                [sys.executable, str(ROOT / "fill_report.py"), "--json", str(rf), "--output", str(target)],
                check=True,
            )
            print(f"locked {out.name}, wrote {target.name}")
            continue
        print(f"refilled {target.name}")


if __name__ == "__main__":
    main()
