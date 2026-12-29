from __future__ import annotations

import json
import re

KINDS = {"USER_TABLE": "table", "VIEW": "view", "SQL_STORED_PROCEDURE": "procedure", "SQL_TRIGGER": "trigger",
         "SQL_SCALAR_FUNCTION": "function", "SQL_INLINE_TABLE_VALUED_FUNCTION": "function",
         "SQL_TABLE_VALUED_FUNCTION": "function", "SYNONYM": "synonym", "SQL_AGENT_JOB": "job"}


def kind(name):
    return KINDS.get(name, name.lower())


def _note(d):
    notes = [kind(d.type)] + (["writes"] if d.writes else []) + ([] if d.certain else ["possible, dynamic SQL"])
    return ", ".join(notes)


def tree(title, found) -> str:
    children, names = {}, {d.name for d in found}
    root = object()
    for d in found:  # a parent may be missing from the list, for example when it was already updated
        children.setdefault(d.via if d.via in names else root, []).append(d)
    out = [title]

    def walk(name, prefix):
        items = children.get(name, [])
        for n, d in enumerate(items, 1):
            last = n == len(items)
            out.append(f"{prefix}{'└─ ' if last else '├─ '}{d.name}  ({_note(d)})")
            walk(d.name, prefix + ("   " if last else "│  "))
    walk(root, "")
    return "\n".join(out)


def mermaid(root, found) -> str:
    ids = {root: "n0", **{d.name: f"n{i}" for i, d in enumerate(found, 1)}}

    def label(text):
        return re.sub(r'["<>]', lambda m: f"#{ord(m.group())};", text)
    out = ["graph LR", f'  n0["{label(root)}"]']
    for d in found:
        out.append(f'  {ids[d.name]}["{label(d.name)}<br/>{label(kind(d.type))}"]')
        out.append(f"  {ids[d.via]} {'-->' if d.certain else '-.->'} {ids[d.name]}")
    return "\n".join(out)


def as_json(value) -> str:
    return json.dumps(value, default=vars, indent=2, ensure_ascii=False)


def _cell(text):
    return " ".join((text or "").split()).replace("|", "\\|")


def docs(snapshot) -> str:
    """A data dictionary in Markdown."""
    used_by = {}
    for name, item in snapshot["objects"].items():
        for target in item["uses"]:
            used_by.setdefault(target, []).append(name)
    objects = snapshot["objects"]
    out = [f"# {snapshot['database']}", "", "| Object | Type | Description |", "|---|---|---|"]
    out += [f"| {_cell(n)} | {kind(o['type'])} | {_cell(o['description'])} |" for n, o in objects.items()]
    for name, item in objects.items():
        out += ["", f"## {name}", "", f"Type: {kind(item['type'])}"]
        if item["description"]:
            out += ["", " ".join(item["description"].split())]
        if item["columns"]:
            keys = {own: f"{target}.{key}" for own, target, key in item["foreign_keys"]}
            out += ["", "| Column | Type | NULL | References | Description |", "|---|---|---|---|---|"]
            out += [f"| {_cell(c)} | {v['type']} | {'yes' if v['nullable'] else 'no'} | {_cell(keys.get(c))} | "
                    f"{_cell(v['description'])} |" for c, v in item["columns"].items()]
        if item["uses"]:
            out += ["", "Uses: " + ", ".join(sorted(item["uses"]))]
        if name in used_by:
            out += ["", "Used by: " + ", ".join(sorted(used_by[name]))]
    return "\n".join(out)
