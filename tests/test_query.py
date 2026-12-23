import pytest

from datalens.profile import profile
from datalens.query import QueryError, run_query


def test_select_and_truncation(sales):
    out = run_query(sales, "select region, sum(revenue) r from sales group by 1 order by 1")
    assert out["columns"] == ["region", "r"] and len(out["rows"]) == 4 and not out["truncated"]
    assert run_query(sales, "select * from sales", max_rows=5)["truncated"]


@pytest.mark.parametrize("sql", [
    "drop view sales",
    "select 1; drop view sales",
    "copy sales to '/tmp/leak.csv'",
    "attach '/tmp/x.db' as x",
    "install httpfs",
    "set enable_external_access=true",
    "pragma database_list",
    "select * from read_text('/etc/hosts')",
    "select * from read_csv('/etc/hosts')",
    "select * from '/etc/hosts'",
    "select * from glob('/*')",
    "select * from read_csv('https://example.com/a.csv')",
    "select getenv('HOME')",
    "select * from duckdb_views()",
    "select current_setting('allowed_paths')",
    "not sql at all",
    'select * from "duckdb_views"()',
    'select "current_setting"(\'secret_directory\')',
    "select current_setting /* x */ ('secret_directory')",
    "select * from information_schema.tables",
    "select * from sqlite_master",
    "select * from pg_catalog.pg_settings",
    "select * from query('select 1')",
    "describe '/etc/hosts'",
    "show all tables",
    "select * from pg_settings, (with pg_settings as (select 1) select 1)",
    "with duckdb_settings as (select 1) select * from duckdb_settings",
    "select * from x, (with x as (select 1) select 1)",
])
def test_hostile_sql_is_refused(sales, sql):
    with pytest.raises(QueryError):
        run_query(sales, sql)


def test_cannot_read_other_workspace(sales, tmp_path):
    other = tmp_path / "secret.parquet"
    other.write_bytes(sales.path("sales").read_bytes())
    with pytest.raises(QueryError):
        run_query(sales, f"select * from read_parquet('{other}')")


def test_runaway_query_times_out(sales):
    with pytest.raises(QueryError, match="exceeded"):
        run_query(sales, "select count(*) from range(100000000000) a, range(1000) b where a.range=-1",
                  timeout=0.3)


def test_profile(sales):
    p = profile(sales, "sales")
    roles = {c["name"]: c["role"] for c in p["columns"]}
    assert roles == {"order_date": "time", "region": "category", "product": "category", "units": "measure",
                     "discount": "measure", "revenue": "measure", "cost": "measure"}
    assert p["rows"] == 2924 and p["suggestions"] and len(p["preview"]["rows"]) == 20


def test_allowed_shapes(sales):
    ok = ["with a as (select region from sales) select count(*) from a", "select * from range(3)",
          "describe sales", "select * from SALES limit 1"]
    for sql in ok:
        assert run_query(sales, sql)["rows"]


def test_result_bytes_are_bounded(sales):
    out = run_query(sales, "select repeat('x', 1000000) from range(100)", max_rows=100)
    assert out["truncated"] and len(out["rows"]) < 6
