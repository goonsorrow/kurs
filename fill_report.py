# -*- coding: utf-8 -*-
"""Подставляет report_fill.json в template_gost.docx.

Шаблон не перезаписывается. Результат — отдельный docx.
Метка {{КЛЮЧ}} заменяется на placeholders[КЛЮЧ].value целиком.
Пустое value не подставляется: метка остаётся, чтобы её было видно.
"""
import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TOKEN = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
HERE = Path(__file__).resolve().parent


def register_namespaces(xml_bytes):
    head = xml_bytes[:6000].decode("utf-8", errors="ignore")
    for prefix, uri in re.findall(r'xmlns:([A-Za-z0-9]+)="([^"]+)"', head):
        ET.register_namespace(prefix, uri)


def load_values(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    block = data.get("placeholders")
    if not isinstance(block, dict):
        raise SystemExit(f"В {path} нет объекта placeholders")
    values = {}
    empty = []
    for key, item in block.items():
        if isinstance(item, dict):
            value = item.get("value", "")
        else:
            value = item
        if value is None:
            value = ""
        value = str(value)
        if value == "":
            empty.append(key)
        else:
            values[key] = value
    return values, empty


def paragraph_text(paragraph):
    return "".join((t.text or "") for t in paragraph.iter(f"{W}t"))


def replace_in_text(text, values, empty, unknown):
    def repl(match):
        key = match.group(1)
        if key in values:
            return values[key]
        if key not in empty:
            unknown.add(key)
        return match.group(0)

    new = TOKEN.sub(repl, text)
    applied = sum(1 for key in TOKEN.findall(text) if key in values)
    return new, applied if new != text else 0


def fill_part(xml_bytes, values, empty):
    if b"{{" not in xml_bytes:
        return xml_bytes, 0, set()
    register_namespaces(xml_bytes)
    root = ET.fromstring(xml_bytes)
    unknown = set()
    applied = 0

    for node in root.iter(f"{W}t"):
        if not node.text or "{{" not in node.text:
            continue
        new, count = replace_in_text(node.text, values, empty, unknown)
        if count:
            node.text = new
            applied += count

    for paragraph in root.iter(f"{W}p"):
        nodes = [t for t in paragraph.iter(f"{W}t")]
        joined = "".join((t.text or "") for t in nodes)
        if "{{" not in joined or not TOKEN.search(joined):
            continue
        if any(TOKEN.search(t.text or "") and any(k in values for k in TOKEN.findall(t.text or "")) for t in nodes):
            continue
        new, count = replace_in_text(joined, values, empty, unknown)
        if not count:
            continue
        nodes[0].text = new
        for extra in nodes[1:]:
            extra.text = ""
        applied += count

    body = ET.tostring(root, encoding="utf-8")
    if xml_bytes.startswith(b"<?xml"):
        body = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + body
    return body, applied, unknown


def fill_docx(template, output, values, empty):
    template = Path(template)
    output = Path(output)
    if template.resolve() == output.resolve():
        raise SystemExit("Выходной файл совпадает с шаблоном. Укажите другой --output.")
    applied = 0
    unknown = set()
    with zipfile.ZipFile(template, "r") as zin:
        parts = [(info, zin.read(info.filename)) for info in zin.infolist()]
    written = []
    for info, data in parts:
        if info.filename.startswith("word/") and info.filename.endswith(".xml") and b"{{" in data:
            data, count, part_unknown = fill_part(data, values, empty)
            applied += count
            unknown |= part_unknown
        written.append((info, data))
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w") as zout:
        for info, data in written:
            zout.writestr(info, data)
    return applied, unknown


def leftover_keys(path):
    found = set()
    with zipfile.ZipFile(path, "r") as z:
        for name in z.namelist():
            if name.startswith("word/") and name.endswith(".xml"):
                text = z.read(name).decode("utf-8")
                found.update(TOKEN.findall(text))
    return found


def main():
    parser = argparse.ArgumentParser(description="Заполнить template_gost.docx из report_fill.json")
    parser.add_argument("--template", type=Path, default=HERE / "template_gost.docx")
    parser.add_argument("--json", dest="json_path", type=Path, default=HERE / "report_fill.json")
    parser.add_argument("--output", type=Path, default=HERE / "Курсовая_заполненная.docx")
    args = parser.parse_args()

    values, empty = load_values(args.json_path)
    applied, unknown = fill_docx(args.template, args.output, values, set(empty))
    left = leftover_keys(args.output)
    print(f"Записан {args.output}")
    print(f"Подставлено меток: {applied}")
    if empty:
        skipped = sorted(set(empty) & left)
        print("Пустые value, метка оставлена: " + ", ".join(skipped or sorted(empty)))
    if unknown:
        print("Нет ключа в JSON: " + ", ".join(sorted(unknown)))
    unexpected = sorted(left - set(empty) - unknown)
    if unexpected:
        print("Остались метки, для которых value не пустой: " + ", ".join(unexpected))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
