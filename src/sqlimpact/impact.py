"""Walks a snapshot from an object to everything that depends on it."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .snapshot import strip


@dataclass
class Dependent:
    name: str
    type: str
    depth: int
    via: str
    writes: bool = False
    certain: bool = True  # False: found by name in the text, for example in dynamic SQL


def find(snapshot, text):
    """Resolves "schema.object" or "schema.object.column", ignoring case and brackets."""
    text = text.replace("[", "").replace("]", "")
    objects = {name.lower(): name for name in snapshot["objects"]}
    if text.lower() in objects:
        return objects[text.lower()], None
    head, _, column = text.rpartition(".")
    if head.lower() in objects:
        name = objects[head.lower()]
        for known in snapshot["objects"][name]["columns"]:
            if known.lower() == column.lower():
                return name, known
        raise LookupError(f"{name} has no column {column}")
    close = [n for n in snapshot["objects"] if n.split(".", 1)[1].lower() == text.split(".")[-1].lower()]
    raise LookupError(f"{text} not found" + (f", did you mean {', '.join(close)}?" if close else ""))


def _mentions(sql, full):
    """True if the text names the object, with or without schema and brackets."""
    schema, name = (re.escape(p) for p in full.split(".", 1))
    pattern = rf"(?<![\w\]@#$.])(?:\[?{schema}\]?\s*\.\s*)?\[?{name}\]?(?![\w@#$])"
    return re.search(pattern, sql, re.IGNORECASE) is not None


def _direct(snapshot, target, column):
    for name, item in snapshot["objects"].items():
        use = item["uses"].get(target)
        if use:
            # columns=None means that SQL Server could not tell, so the object stays in the list.
            if column is None or use["columns"] is None or column in use["columns"]:
                yield name, item["type"], use["writes"], True
        elif name != target and item.get("dynamic_sql"):
            sql = strip(item["definition"])
            if _mentions(sql, target) and (column is None or re.search(rf"\b{re.escape(column)}\b", sql, re.I)):
                yield name, item["type"], False, False
        for own, referenced, key in item["foreign_keys"]:
            if referenced == target and name != target and column in (None, key):
                yield name, f"FOREIGN KEY ({own})", False, True
    for step in snapshot["jobs"]:
        if _mentions(strip(step["command"]), target):
            yield f"job: {step['job']} / {step['step']}", "SQL_AGENT_JOB", False, True


def dependents(snapshot, target, column=None) -> list:
    """Breadth first, so every object is listed once with its shortest path."""
    found, seen, queue = [], {target}, [(target, column, 0, True)]
    while queue:
        current, col, depth, certain = queue.pop(0)
        for name, kind, writes, sure in sorted(_direct(snapshot, current, col)):
            if name in seen:
                continue
            seen.add(name)
            found.append(Dependent(name, kind, depth + 1, current, writes, sure and certain))
            # A child table does not change when its parent does, and nothing depends on a job.
            if not kind.startswith(("FOREIGN KEY", "SQL_AGENT_JOB")):
                queue.append((name, None, depth + 1, sure and certain))
    return found


def compare(old, new) -> list:
    """Breaking changes between two snapshots, each with the dependents that were not updated."""
    changes = []
    for name, before in old["objects"].items():
        after = new["objects"].get(name)
        if after is None:
            changes.append((name, None, "object was dropped"))
            continue
        for column, was in before["columns"].items():
            now = after["columns"].get(column)
            if now is None:
                changes.append((name, column, "column was dropped"))
            elif now["type"] != was["type"]:
                changes.append((name, column, f"type changed from {was['type']} to {now['type']}"))
            elif was["nullable"] and not now["nullable"] and before["type"] == "USER_TABLE":
                changes.append((name, column, "column no longer accepts NULL"))
    result = []
    for name, column, what in changes:
        affected = []
        for d in dependents(old, name, column):
            if d.type == "SYNONYM" and column:
                continue  # a synonym has no columns; the objects behind it are listed anyway
            if d.type == "SQL_AGENT_JOB":
                job, step = d.name[len("job: "):].split(" / ", 1)
                commands = [[s["command"] for s in side["jobs"] if (s["job"], s["step"]) == (job, step)]
                            for side in (old, new)]
                if not commands[1] or commands[0] != commands[1]:
                    continue
            else:
                now = new["objects"].get(d.name)
                if now is None or now.get("definition") != old["objects"][d.name].get("definition"):
                    continue  # dropped or edited in the same release
            affected.append(d)
        result.append({"object": name, "column": column, "change": what, "affected": affected})
    return result
