# sqlimpact

[![tests](https://github.com/oneznamov/sqlimpact/actions/workflows/ci.yml/badge.svg)](https://github.com/oneznamov/sqlimpact/actions/workflows/ci.yml)

Shows what breaks in SQL Server **before** you change a table, view or procedure.

"Can we drop this column?" usually means an afternoon of searching. sqlimpact answers it with one command: views on top of views, procedures, triggers, foreign keys, synonyms and SQL Agent jobs, down to a single column.

```console
$ sqlimpact impact examples/sales.json dbo.sales.amount
dbo.sales.amount
├─ dbo.export_table  (procedure, possible, dynamic SQL)
├─ dbo.load_sale  (procedure, writes)
├─ dbo.receipts  (synonym)
└─ mart.daily_sales  (view)
   └─ mart.city_sales  (view)
```

`dbo.export_table` builds its query as a string, so SQL Server itself does not know about this dependency. sqlimpact searches the text and marks the match as possible.

## Install

```bash
pip install git+https://github.com/oneznamov/sqlimpact
```

Python 3.9 or later. Tested with SQL Server 2019 and 2022. To try it without a database, clone the repository and run the command above.

## Use

Save the structure of a database once. All other commands work offline on that file:

```bash
export MSSQL_HOST=db1 MSSQL_USER=reader MSSQL_PASSWORD='...'
sqlimpact snapshot Sales -o sales.json

sqlimpact impact sales.json dbo.sales           # an object
sqlimpact impact sales.json dbo.sales.amount    # one column
sqlimpact docs sales.json > dictionary.md       # a data dictionary
```

`impact` also prints `--format json` and `--format mermaid`. GitHub draws the second one as a diagram:

```mermaid
graph LR
  n0["dbo.sales"]
  n1["dbo.export_table<br/>procedure"]
  n0 -.-> n1
  n2["dbo.load_sale<br/>procedure"]
  n0 --> n2
  n4["mart.daily_sales<br/>view"]
  n0 --> n4
  n5["mart.city_sales<br/>view"]
  n4 --> n5
```

### Check a release

Take a snapshot of production and one of the test server with the new version, then compare:

```console
$ sqlimpact diff examples/sales.json examples/sales_next.json
dbo.sales.discount: column was dropped
└─ dbo.discount_report  (procedure)
```

The exit code is 1 when something still depends on a dropped object, a dropped column, a changed type or a column that no longer accepts NULL. Objects that were edited in the same release are not listed, so a finished migration passes.

## Permissions

The tool only runs SELECT on system views. This is enough:

```sql
CREATE USER reader FOR LOGIN reader;
GRANT VIEW DEFINITION TO reader;
GRANT SELECT ON sys.sql_expression_dependencies TO reader;
```

To include SQL Agent jobs, add the user to `db_datareader` in `msdb`. Without it you get a warning and a snapshot without jobs.

A snapshot contains the source code of views, procedures and job steps, but no table data. Treat it like the code itself: passwords written in procedures end up in it.

## Limits

- One database at a time. Links to other databases and servers are not followed.
- Queries inside applications, Power BI, Excel and SSIS are not visible to SQL Server, so they are not listed.
- Dynamic SQL is found by name. A name assembled from pieces cannot be found.
- Column precision applies to the first level. Behind a view, everything that uses the view is listed.
- Encrypted objects are listed, but not searched.

## License

MIT
