"""Runs against SQL Server. Creates and drops the database sqlimpact_test."""
import json
import os
import re
from pathlib import Path

import pytest

from sqlimpact.cli import main

pytestmark = pytest.mark.skipif("MSSQL_PASSWORD" not in os.environ, reason="no SQL Server")
DB, JOB = "sqlimpact_test", "sqlimpact nightly"


@pytest.fixture(scope="module")
def execute():
    import pymssql
    with pymssql.connect(server=os.environ.get("MSSQL_HOST", "localhost"), user=os.environ.get("MSSQL_USER", "sa"),
                         password=os.environ["MSSQL_PASSWORD"], autocommit=True) as connection:
        with connection.cursor() as cursor:
            def clean():
                cursor.execute("USE master")
                cursor.execute(f"IF DB_ID('{DB}') IS NOT NULL DROP DATABASE {DB}")
                cursor.execute(f"IF EXISTS (SELECT 1 FROM msdb.dbo.sysjobs WHERE name='{JOB}') "
                               f"EXEC msdb.dbo.sp_delete_job @job_name='{JOB}'")
            clean()
            cursor.execute(f"CREATE DATABASE {DB}")
            cursor.execute(f"USE {DB}")
            script = (Path(__file__).parent.parent / "examples" / "sales.sql").read_text()
            for batch in re.split(r"(?m)^GO$", script):
                if batch.strip():
                    cursor.execute(batch)
            cursor.execute(f"EXEC msdb.dbo.sp_add_job @job_name='{JOB}'")
            cursor.execute(f"EXEC msdb.dbo.sp_add_jobstep @job_name='{JOB}', @step_name='Export', "
                           f"@database_name='{DB}', @command='EXEC dbo.export_table N''1=1'''")
            yield cursor.execute
            clean()


def impact(path, target, capsys):
    assert main(["impact", str(path), target, "--format", "json"]) == 0
    return {d["name"]: d for d in json.loads(capsys.readouterr().out)["dependents"]}


def test_limited_login(execute, tmp_path, monkeypatch, capsys):
    full, limited = tmp_path / "full.json", tmp_path / "limited.json"
    assert main(["snapshot", DB, "-o", str(full)]) == 0
    execute("IF SUSER_ID('sqlimpact_reader') IS NOT NULL DROP LOGIN sqlimpact_reader")
    execute("CREATE LOGIN sqlimpact_reader WITH PASSWORD = 'Local_test_456'")
    execute("CREATE USER sqlimpact_reader FOR LOGIN sqlimpact_reader")
    execute("GRANT SELECT ON sys.sql_expression_dependencies TO sqlimpact_reader")
    monkeypatch.setenv("MSSQL_USER", "sqlimpact_reader")
    monkeypatch.setenv("MSSQL_PASSWORD", "Local_test_456")
    main(["snapshot", DB, "-o", str(limited)])
    assert "no VIEW DEFINITION" in capsys.readouterr().err

    execute("GRANT VIEW DEFINITION TO sqlimpact_reader")
    assert main(["snapshot", DB, "-o", str(limited)]) == 0
    assert "jobs were not read" in capsys.readouterr().err
    assert json.loads(limited.read_text())["objects"] == json.loads(full.read_text())["objects"]


def test_snapshot_impact_and_diff(execute, tmp_path, capsys):
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    assert main(["snapshot", DB, "-o", str(old)]) == 0
    assert json.loads(old.read_text())["warnings"] == []
    capsys.readouterr()

    amount = impact(old, "dbo.sales.amount", capsys)
    assert {"mart.daily_sales", "mart.city_sales", "dbo.load_sale", "dbo.export_table",
            f"job: {JOB} / Export"} <= set(amount)
    assert "dbo.discount_report" not in amount
    assert amount["mart.city_sales"]["via"] == "mart.daily_sales"
    assert amount["dbo.load_sale"]["writes"] and not amount["dbo.export_table"]["certain"]
    assert "dbo.sales" in impact(old, "dbo.stores.store_id", capsys)
    assert "dbo.discount_report" in impact(old, "dbo.sales.discount", capsys)

    main(["impact", str(old), "dbo.sales"])
    main(["docs", str(old)])
    out = capsys.readouterr().out
    print(out)
    assert "| amount | decimal(10,2) | no |  | Gross amount, UAH |" in out

    execute("ALTER TABLE dbo.sales DROP COLUMN discount")
    execute("CREATE PROCEDURE dbo.early AS SELECT x FROM dbo.not_there_yet")
    assert main(["snapshot", DB, "-o", str(new)]) == 0
    assert "dbo.discount_report: columns could not be resolved" in capsys.readouterr().err
    assert main(["diff", str(old), str(new)]) == 1
    out = capsys.readouterr().out
    assert "dbo.sales.discount: column was dropped" in out and "dbo.discount_report" in out
    assert "daily_sales" not in out
