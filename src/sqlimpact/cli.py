from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, render
from .impact import compare, dependents, find
from .snapshot import VERSION, take


def _parser():
    parser = argparse.ArgumentParser(
        prog="sqlimpact", description="See what breaks in SQL Server before you change something.",
        epilog="Connection for the snapshot: MSSQL_HOST, MSSQL_PORT, MSSQL_USER, MSSQL_PASSWORD.")
    parser.add_argument("--version", action="version", version=f"sqlimpact {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    snap = commands.add_parser("snapshot", help="save the structure of a database to a JSON file")
    snap.add_argument("database")
    snap.add_argument("-o", "--output", type=Path, required=True)

    show = commands.add_parser("impact", help="list everything that depends on an object or a column")
    show.add_argument("snapshot", type=Path)
    show.add_argument("target", help="schema.object or schema.object.column")
    show.add_argument("--format", choices=("text", "json", "mermaid"), default="text")

    diff = commands.add_parser("diff", help="find breaking changes; exit code 1 if something still depends on them")
    diff.add_argument("old", type=Path)
    diff.add_argument("new", type=Path)
    diff.add_argument("--format", choices=("text", "json"), default="text")

    docs = commands.add_parser("docs", help="write a data dictionary in Markdown")
    docs.add_argument("snapshot", type=Path)
    return parser


def _load(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ValueError(f"{path.name} is not a sqlimpact snapshot of version {VERSION}")
    return data


def _snapshot(args):
    import pymssql

    if "MSSQL_PASSWORD" not in os.environ:
        raise ValueError("set MSSQL_PASSWORD")
    try:
        with pymssql.connect(server=os.environ.get("MSSQL_HOST", "localhost"),
                             port=os.environ.get("MSSQL_PORT", "1433"), user=os.environ.get("MSSQL_USER", "sa"),
                             password=os.environ["MSSQL_PASSWORD"], database=args.database,
                             autocommit=True, login_timeout=15) as connection:
            data = take(connection)
    except pymssql.Error as error:
        raise ValueError(error) from None
    args.output.write_text(render.as_json(data) + "\n", encoding="utf-8")
    for warning in data["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    print(f"{args.output}: {len(data['objects'])} objects, {len(data['jobs'])} job steps")
    return 0


def _impact(args):
    data = _load(args.snapshot)
    name, column = find(data, args.target)
    found = dependents(data, name, column)
    title = f"{name}.{column}" if column else name
    if args.format == "json":
        print(render.as_json({"target": title, "dependents": found}))
    elif args.format == "mermaid":
        print(render.mermaid(name, found))
    else:
        print(render.tree(title, found) if found else f"{title}: nothing depends on it")
    return 0


def _diff(args):
    changes = compare(_load(args.old), _load(args.new))
    if args.format == "json":
        print(render.as_json(changes))
    else:
        for c in changes:
            title = f"{c['object']}{'.' + c['column'] if c['column'] else ''}: {c['change']}"
            print(render.tree(title, c["affected"]) if c["affected"] else f"{title} (nothing left depends on it)")
        if not changes:
            print("No breaking changes")
    return 1 if any(c["affected"] for c in changes) else 0


def main(argv=None):
    args = _parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # tree lines are not in every Windows code page
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.command == "snapshot":
            return _snapshot(args)
        if args.command == "impact":
            return _impact(args)
        if args.command == "diff":
            return _diff(args)
        print(render.docs(_load(args.snapshot)))
        return 0
    except (OSError, ValueError, LookupError) as error:
        print(f"sqlimpact: {error.args[0] if isinstance(error, LookupError) else error}", file=sys.stderr)
        return 2
