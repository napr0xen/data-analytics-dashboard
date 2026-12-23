"""Run untrusted SQL: one SELECT, against views over the workspace's own files, in a locked DuckDB.

DuckDB's settings are defence in depth, not an OS sandbox; see README "Security".
"""

import datetime as dt
import decimal
import math
import re
import threading
from contextlib import closing

import duckdb

from .ingest import literal, quote
from .store import Workspace

MAX_ROWS = 5000
TIMEOUT_SECONDS = 20
# Introspection functions would reveal server file paths.
BLOCKED = re.compile(r"\b(duckdb_\w+|pragma_\w+|current_setting)\s*\(", re.IGNORECASE)


class QueryError(ValueError):
    pass


def jsonable(value):
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, (float, decimal.Decimal)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (dt.date, dt.datetime, dt.time)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    return str(value)


def run_query(workspace: Workspace, sql: str, max_rows: int = 1000, timeout: float = TIMEOUT_SECONDS) -> dict:
    max_rows = max(1, min(int(max_rows), MAX_ROWS))
    if len(sql) > 20_000:
        raise QueryError("Query is too long")
    if BLOCKED.search(sql):
        raise QueryError("System introspection functions are not allowed")
    datasets = workspace.datasets()
    config = {"threads": 1, "memory_limit": "1GB", "autoinstall_known_extensions": False,
              "autoload_known_extensions": False}
    with closing(duckdb.connect(config=config)) as con:
        try:
            statements = con.extract_statements(sql)
        except duckdb.Error as exc:
            raise QueryError(str(exc).split("\n\n")[0][:500]) from exc
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise QueryError("Only a single read-only SELECT statement is allowed")
        con.execute("SET allowed_paths=?", [[str(workspace.path(d["name"])) for d in datasets]])
        con.execute("SET enable_external_access=false")
        for d in datasets:
            con.execute(f"CREATE VIEW {quote(d['name'])} AS SELECT * FROM "
                        f"read_parquet({literal(str(workspace.path(d['name'])))})")
        con.execute("SET lock_configuration=true")
        timer = threading.Timer(timeout, con.interrupt)
        timer.start()
        try:
            cursor = con.execute(statements[0])
            columns = [c[0] for c in cursor.description]
            rows = cursor.fetchmany(max_rows + 1)
        except duckdb.InterruptException as exc:
            raise QueryError(f"Query exceeded {timeout:g} seconds") from exc
        except duckdb.Error as exc:
            message = str(exc).replace(str(workspace.data_dir), "").split("\n\n")[0]
            raise QueryError(message[:500]) from exc
        finally:
            timer.cancel()
    return {"columns": columns, "rows": [[jsonable(v) for v in r] for r in rows[:max_rows]],
            "truncated": len(rows) > max_rows}


def load_frame(workspace: Workspace, name: str):
    """The whole dataset as a pandas frame, for statistics."""
    workspace.dataset(name)
    with closing(duckdb.connect(config={"threads": 1})) as con:
        return con.execute(f"SELECT * FROM read_parquet({literal(str(workspace.path(name)))})").df()
