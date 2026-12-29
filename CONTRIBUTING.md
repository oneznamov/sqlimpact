# Contributing

Bug reports and pull requests are welcome.

```bash
git clone https://github.com/oneznamov/sqlimpact
cd sqlimpact
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
ruff check .
python -m pytest
```

The tests in `tests/test_server.py` are skipped unless `MSSQL_PASSWORD` is set. They create and delete their own objects and need a login with full rights, so use a disposable server:

```bash
docker run -d -p 1433:1433 -e ACCEPT_EULA=Y -e MSSQL_AGENT_ENABLED=true -e MSSQL_SA_PASSWORD=Local_test_123 mcr.microsoft.com/mssql/server:2022-latest
export MSSQL_PASSWORD=Local_test_123
```

A bug report is most useful with the command, the output and the smallest input that shows the problem. Remove real names, passwords and business data first.

A pull request should include a test that fails without the change.
