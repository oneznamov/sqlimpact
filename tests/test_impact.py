import json

import pytest

from sqlimpact.cli import main
from sqlimpact.impact import compare, dependents, find
from sqlimpact.render import docs, mermaid, tree
from sqlimpact.snapshot import strip, type_name


def obj(kind="VIEW", columns=(), uses=None, definition="x", dynamic=False, keys=()):
    item = {"type": kind, "description": None, "foreign_keys": [list(k) for k in keys],
            "columns": {c: {"type": "int", "nullable": True, "description": None} for c in columns},
            "uses": {t: {"columns": c, "writes": w} for t, (c, w) in (uses or {}).items()}}
    if kind != "USER_TABLE":
        item.update(definition=definition, dynamic_sql=dynamic)
    return item


@pytest.fixture
def snap():
    return {"version": 1, "database": "db", "warnings": [], "jobs": [
        {"job": "Nightly", "step": "Load", "command": "EXEC [dbo].[load_t] -- v2"}], "objects": {
        "dbo.t": obj("USER_TABLE", ["a", "b"]),
        "dbo.child": obj("USER_TABLE", ["t_a"], keys=[("t_a", "dbo.t", "a")]),
        "dbo.v1": obj(uses={"dbo.t": (["a"], False)}, columns=["a"]),
        "dbo.v2": obj(uses={"dbo.v1": (["a"], False)}),
        "dbo.unclear": obj(uses={"dbo.t": (None, False)}),
        "dbo.load_t": obj("SQL_STORED_PROCEDURE", uses={"dbo.t": (["b"], True)}),
        "dbo.dyn": obj("SQL_STORED_PROCEDURE", definition="exec('select a from t')", dynamic=True),
        "dbo.commented": obj("SQL_STORED_PROCEDURE", definition="exec('x') -- dbo.t", dynamic=True),
        "dbo.similar": obj("SQL_STORED_PROCEDURE", definition="exec('select a from t_old')", dynamic=True)}}


def names(found):
    return {d.name: d.depth for d in found}


def test_object_impact(snap):
    assert names(dependents(snap, "dbo.t")) == {
        "dbo.child": 1, "dbo.v1": 1, "dbo.unclear": 1, "dbo.load_t": 1, "dbo.dyn": 1, "dbo.v2": 2,
        "job: Nightly / Load": 2}
    certain = {d.name: d.certain for d in dependents(snap, "dbo.t")}
    assert not certain.pop("dbo.dyn") and all(certain.values())


def test_column_impact(snap):
    assert set(names(dependents(snap, "dbo.t", "b"))) == {"dbo.load_t", "dbo.unclear", "job: Nightly / Load"}
    assert "dbo.child" in names(dependents(snap, "dbo.t", "a"))


def test_cycle_ends(snap):
    snap["objects"]["dbo.v1"]["uses"]["dbo.v2"] = {"columns": None, "writes": False}
    assert names(dependents(snap, "dbo.v1")) == {"dbo.v2": 1}


def test_find(snap):
    assert find(snap, "[DBO].[T].[A]") == ("dbo.t", "a")
    with pytest.raises(LookupError, match="no column z"):
        find(snap, "dbo.t.z")
    with pytest.raises(LookupError, match="did you mean dbo.t"):
        find(snap, "sales.t")


def copy(snap):
    return json.loads(json.dumps(snap))


def test_compare_ignores_updated_dependents(snap):
    new = copy(snap)
    del new["objects"]["dbo.t"]["columns"]["a"]
    new["objects"]["dbo.v1"]["definition"] = "fixed"
    change, = compare(snap, new)
    assert (change["object"], change["column"], change["change"]) == ("dbo.t", "a", "column was dropped")
    assert set(names(change["affected"])) == {"dbo.child", "dbo.unclear", "dbo.v2", "dbo.dyn"}


def test_synonym_is_not_broken_by_a_column(snap):
    snap["objects"]["dbo.alias"] = obj("SYNONYM", uses={"dbo.t": (None, False)})
    snap["objects"]["dbo.reader"] = obj(uses={"dbo.alias": (None, False)})
    new = copy(snap)
    del new["objects"]["dbo.t"]["columns"]["b"]
    affected = names(compare(snap, new)[0]["affected"])
    assert "dbo.reader" in affected and "dbo.alias" not in affected


def test_compare_types_and_nulls(snap):
    new = copy(snap)
    new["objects"]["dbo.t"]["columns"]["a"]["type"] = "bigint"
    new["objects"]["dbo.t"]["columns"]["b"]["nullable"] = False
    assert [c["change"] for c in compare(snap, new)] == [
        "type changed from int to bigint", "column no longer accepts NULL"]
    assert compare(snap, copy(snap)) == []


def test_renderers(snap):
    text = tree("dbo.t", dependents(snap, "dbo.t"))
    assert "├─ dbo.load_t  (procedure, writes)\n│  └─ job: Nightly / Load  (job)" in text
    assert "dbo.dyn  (procedure, possible, dynamic SQL)" in text
    assert "-.->" in mermaid("dbo.t", dependents(snap, "dbo.t"))
    assert "Used by: dbo.load_t, dbo.unclear, dbo.v1" in docs(snap)
    assert "| t_a | int | yes | dbo.t.a |" in docs(snap)


def test_helpers():
    assert type_name("nvarchar", 100, 0, 0) == "nvarchar(50)"
    assert type_name("varchar", -1, 0, 0) == "varchar(max)"
    assert type_name("decimal", 9, 10, 2) == "decimal(10,2)"
    assert strip("a -- b\n/* c */ 'it''s -- d'").split() == ["a", "'it''s", "--", "d'"]


def test_exit_codes(snap, tmp_path, capsys):
    old, new, bad = (tmp_path / n for n in ("old.json", "new.json", "bad.json"))
    old.write_text(json.dumps(snap))
    changed = copy(snap)
    del changed["objects"]["dbo.t"]
    new.write_text(json.dumps(changed))
    bad.write_text("{}")
    assert main(["diff", str(old), str(old)]) == 0
    assert main(["diff", str(old), str(new)]) == 1
    assert main(["impact", str(bad), "dbo.t"]) == 2
    assert main(["impact", str(old), "dbo.none"]) == 2
    assert "not a sqlimpact snapshot" in capsys.readouterr().err
