"""Run untrusted SQL: one SELECT, against views over the workspace's own files, in a locked DuckDB.

DuckDB's settings are defence in depth, not an OS sandbox; see README "Security".
"""

import datetime as dt
import decimal
import json
import math
import threading
from contextlib import closing

import duckdb

from .ingest import literal, quote
from .store import Workspace

MAX_ROWS = 5000
MAX_RESULT_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 20
TABLE_FUNCTIONS = {"range", "generate_series", "unnest"}
# Functions that read settings, secrets or run SQL held in a string.
DENIED_FUNCTIONS = {"current_setting", "getvariable", "getenv", "query", "query_table", "which_secret",
                    "json_execute_serialized_sql"}
# Unqualified names with these prefixes can resolve to DuckDB's own catalog views.
SYSTEM_PREFIXES = ("pg_", "sqlite_", "duckdb_", "pragma_")
NOT_ALLOWED = "Only a single read-only SELECT over your datasets is allowed"


class QueryError(ValueError):
    pass


def _nodes(tree):
    if isinstance(tree, dict):
        yield tree
        tree = list(tree.values())
    if isinstance(tree, list):
        for child in tree:
            yield from _nodes(child)


def _scoped(tree, visible: frozenset = frozenset()):
    """Yield every node with the CTE names that are in scope there."""
    if isinstance(tree, dict):
        if "cte_map" in tree:
            names = {e["key"].lower() for e in tree["cte_map"].get("map", [])}
            if any(n.startswith(SYSTEM_PREFIXES) for n in names):
                raise QueryError("CTE names may not start with a system catalog prefix")
            visible = visible | names
        yield tree, visible
        tree = list(tree.values())
    if isinstance(tree, list):
        for child in tree:
            yield from _scoped(child, visible)


def referenced_tables(con, sql: str, datasets: list[str]) -> set[str]:
    """Allow-list check on DuckDB's own parse tree. Returns the datasets the query reads."""
    tree = json.loads(con.execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchone()[0])
    if tree.get("error"):
        raise QueryError(NOT_ALLOWED)
    known = {d.lower(): d for d in datasets}
    used = set()
    for node, ctes in _scoped(tree):
        function = str(node.get("function_name") or "").lower()
        if function.startswith(("duckdb_", "pragma_")) or function in DENIED_FUNCTIONS:
            raise QueryError(f"Function '{function}' is not allowed")
        kind = node.get("type")
        if kind == "TABLE_FUNCTION":
            name = str((node.get("function") or {}).get("function_name", "")).lower()
            if name not in TABLE_FUNCTIONS:
                raise QueryError(f"Table function '{name}' is not allowed")
        elif kind == "SHOW_REF" and node.get("show_type") not in ("DESCRIBE", "SUMMARY"):
            raise QueryError(NOT_ALLOWED)
        elif kind == "BASE_TABLE":
            name = node.get("table_name", "").lower()
            if node.get("schema_name") or node.get("catalog_name") or (name not in known and name not in ctes):
                raise QueryError(f"Unknown table '{node.get('table_name')}'. Available: {', '.join(datasets)}")
            if name in known:  # loaded even when a CTE shadows it, since the CTE may read it
                used.add(known[name])
    return used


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


def tables_used(workspace: Workspace, sql: str) -> list[str]:
    with closing(duckdb.connect()) as con:
        return sorted(referenced_tables(con, sql, [d["name"] for d in workspace.datasets()]))


def run_query(workspace: Workspace, sql: str, max_rows: int = 1000, timeout: float = TIMEOUT_SECONDS) -> dict:
    max_rows = max(1, min(int(max_rows), MAX_ROWS))
    if len(sql) > 20_000:
        raise QueryError("Query is too long")
    datasets = [d["name"] for d in workspace.datasets()]
    config = {"threads": 1, "memory_limit": "1GB", "autoinstall_known_extensions": False,
              "autoload_known_extensions": False}
    with closing(duckdb.connect(config=config)) as con:
        try:
            statements = con.extract_statements(sql)
        except duckdb.Error as exc:
            raise QueryError(str(exc).split("\n\n")[0][:500]) from exc
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise QueryError(NOT_ALLOWED)
        used = referenced_tables(con, sql, datasets)
        # Data is copied into memory so that, once locked, no file path exists anywhere inside DuckDB.
        for name in sorted(used):
            con.execute(f"CREATE TABLE {quote(name)} AS SELECT * FROM "
                        f"read_parquet({literal(str(workspace.path(name)))})")
        con.execute("SET enable_external_access=false")
        con.execute("SET lock_configuration=true")
        timer = threading.Timer(timeout, con.interrupt)
        timer.start()
        rows, size, truncated = [], 0, False
        try:
            cursor = con.execute(statements[0])
            columns = [c[0] for c in cursor.description]
            while batch := cursor.fetchmany(100):
                for raw in batch:
                    row = [jsonable(v) for v in raw]
                    size += len(json.dumps(row))
                    if len(rows) >= max_rows or size > MAX_RESULT_BYTES:
                        truncated = True
                        break
                    rows.append(row)
                if truncated:
                    break
        except duckdb.InterruptException as exc:
            raise QueryError(f"Query exceeded {timeout:g} seconds") from exc
        except duckdb.Error as exc:
            raise QueryError(str(exc).split("\n\n")[0][:500]) from exc
        finally:
            timer.cancel()
    return {"columns": columns, "rows": rows, "truncated": truncated}


def load_frame(workspace: Workspace, name: str):
    """The whole dataset as a pandas frame, for statistics."""
    workspace.dataset(name)
    with closing(duckdb.connect(config={"threads": 1, "memory_limit": "1GB"})) as con:
        return con.execute(f"SELECT * FROM read_parquet({literal(str(workspace.path(name)))})").df()
