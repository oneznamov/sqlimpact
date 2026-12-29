"""Reads the structure of one database into a plain dict that can be saved as JSON.

Only SELECT statements on system views are used. Everything else in the package
works on the saved snapshot and needs no connection.
"""
from __future__ import annotations

import re

VERSION = 1

OBJECTS = """
SELECT o.object_id, s.name, o.name, o.type_desc, m.definition, o.parent_object_id,
       OBJECT_ID(sn.base_object_name), CONVERT(nvarchar(4000), p.value)
FROM sys.objects o
JOIN sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN sys.sql_modules m ON m.object_id = o.object_id
LEFT JOIN sys.synonyms sn ON sn.object_id = o.object_id
LEFT JOIN sys.extended_properties p
  ON p.class = 1 AND p.major_id = o.object_id AND p.minor_id = 0 AND p.name = 'MS_Description'
WHERE o.is_ms_shipped = 0 AND o.type IN ('U', 'V', 'P', 'FN', 'IF', 'TF', 'TR', 'SN')"""

COLUMNS = """
SELECT c.object_id, c.name, t.name, c.max_length, c.precision, c.scale, c.is_nullable,
       CONVERT(nvarchar(4000), p.value)
FROM sys.columns c
JOIN sys.objects o ON o.object_id = c.object_id AND o.is_ms_shipped = 0 AND o.type IN ('U', 'V', 'IF', 'TF')
JOIN sys.types t ON t.user_type_id = c.user_type_id
LEFT JOIN sys.extended_properties p
  ON p.class = 1 AND p.major_id = c.object_id AND p.minor_id = c.column_id AND p.name = 'MS_Description'
ORDER BY c.object_id, c.column_id"""

# referenced_id is empty when a procedure was created before the table it uses.
USES = """
SELECT DISTINCT d.referencing_id, COALESCE(d.referenced_id,
       OBJECT_ID(QUOTENAME(COALESCE(d.referenced_schema_name, 'dbo')) + '.' + QUOTENAME(d.referenced_entity_name)))
FROM sys.sql_expression_dependencies d
WHERE d.referencing_class = 1 AND d.referenced_class = 1 AND d.referenced_server_name IS NULL
  AND (d.referenced_database_name IS NULL OR d.referenced_database_name = DB_NAME())"""

FOREIGN_KEYS = """
SELECT k.parent_object_id, k.referenced_object_id, pc.name, rc.name
FROM sys.foreign_key_columns k
JOIN sys.columns pc ON pc.object_id = k.parent_object_id AND pc.column_id = k.parent_column_id
JOIN sys.columns rc ON rc.object_id = k.referenced_object_id AND rc.column_id = k.referenced_column_id"""

COLUMN_USES = """
SELECT referenced_id, referenced_minor_name, is_updated
FROM sys.dm_sql_referenced_entities(%s, 'OBJECT')
WHERE referenced_id IS NOT NULL AND referenced_class = 1"""

JOBS = """
SELECT j.name, s.step_name, s.command
FROM msdb.dbo.sysjobs j JOIN msdb.dbo.sysjobsteps s ON s.job_id = j.job_id
WHERE s.database_name = DB_NAME() AND s.subsystem = 'TSQL'
ORDER BY j.name, s.step_id"""

DYNAMIC = re.compile(r"\bsp_executesql\b|\bexec(?:ute)?\s*\(", re.IGNORECASE)


def type_name(name, max_length, precision, scale) -> str:
    if name in ("nvarchar", "nchar", "varchar", "char", "varbinary", "binary"):
        if max_length == -1:
            return f"{name}(max)"
        return f"{name}({max_length // 2 if name.startswith('n') else max_length})"
    if name in ("decimal", "numeric"):
        return f"{name}({precision},{scale})"
    if name in ("datetime2", "time", "datetimeoffset"):
        return f"{name}({scale})"
    return name


def take(connection) -> dict:
    """Returns the snapshot. "warnings" lists what could not be read."""
    import pymssql

    warnings = []
    with connection.cursor() as cursor:
        def rows(sql, *args):
            cursor.execute(sql, args or None)
            return cursor.fetchall()

        database = rows("SELECT DB_NAME()")[0][0]
        if not rows("SELECT HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'VIEW DEFINITION')")[0][0]:
            warnings.append("the login has no VIEW DEFINITION permission, so the snapshot is incomplete")
        names, objects, edges = {}, {}, set()
        for object_id, schema, name, kind, definition, parent, base, description in rows(OBJECTS):
            names[object_id] = full = f"{schema}.{name}"
            objects[full] = {"type": kind, "description": description, "columns": {}, "uses": {}, "foreign_keys": []}
            if definition is not None:
                objects[full]["definition"] = definition
                objects[full]["dynamic_sql"] = bool(DYNAMIC.search(strip(definition)))
            elif kind not in ("USER_TABLE", "SYNONYM"):
                warnings.append(f"{full}: definition is hidden or encrypted")
            edges.update((object_id, target) for target in (parent, base) if target)
        for object_id, name, kind, length, precision, scale, nullable, description in rows(COLUMNS):
            objects[names[object_id]]["columns"][name] = {
                "type": type_name(kind, length, precision, scale), "nullable": bool(nullable),
                "description": description}
        edges.update(rows(USES))
        for source, target in edges:
            if source in names and target in names and source != target:
                objects[names[source]]["uses"][names[target]] = {"columns": None, "writes": False}
        for source, target, column, referenced in rows(FOREIGN_KEYS):
            objects[names[source]]["foreign_keys"].append([column, names[target], referenced])

        for full, item in objects.items():
            if not item["uses"] or "definition" not in item:
                continue
            schema, name = full.split(".", 1)
            quoted = ".".join("[" + part.replace("]", "]]") + "]" for part in (schema, name))
            try:
                found = rows(COLUMN_USES, quoted)
            except pymssql.Error:
                # Typical reason: the object already refers to something that does not exist.
                warnings.append(f"{full}: columns could not be resolved, the object may be broken")
                continue
            for target, column, updated in found:
                use = item["uses"].get(names.get(target))
                if use is None:
                    continue
                use["writes"] = use["writes"] or bool(updated)
                if column:
                    use["columns"] = sorted({*(use["columns"] or []), column})
        try:
            jobs = [{"job": j, "step": s, "command": c} for j, s, c in rows(JOBS)]
        except pymssql.Error:
            jobs = []
            warnings.append("jobs were not read: no access to msdb")
    return {"version": VERSION, "database": database, "objects": dict(sorted(objects.items())),
            "jobs": jobs, "warnings": sorted(warnings)}


def strip(sql) -> str:
    """Removes comments, so that names mentioned in them do not count. Strings are kept."""
    pattern = r"('(?:[^']|'')*')|--[^\n]*|/\*.*?\*/"
    return re.sub(pattern, lambda m: m.group(1) or " ", sql, flags=re.DOTALL)
