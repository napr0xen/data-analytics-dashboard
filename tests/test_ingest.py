import sqlite3

import pandas as pd
import pytest

from datalens.ingest import IngestError, ingest


def types(dataset):
    return {c["name"]: c["type"] for c in dataset["columns"]}


def test_csv_types_and_hash(sales):
    ds = sales.dataset("sales")
    assert ds["rows"] == 2924
    assert types(ds) == {"order_date": "datetime", "region": "string", "product": "string",
                         "units": "integer", "discount": "number", "revenue": "number", "cost": "number"}
    assert len(ds["sha256"]) == 64


def test_formatted_text_is_retyped_and_reported(workspace, tmp_path):
    path = tmp_path / "m.csv"
    path.write_text('when,price,zip\n25/12/2025,"$1,200.50",00501\n13/01/2026,$80,02134\n')
    [ds] = ingest(workspace, path, "money.csv")
    assert types(ds) == {"when": "datetime", "price": "number", "zip": "string"}
    assert ds["notes"] == ["'price': converted formatted text to numbers"]


def test_excel_json_sqlite(workspace, tmp_path):
    xlsx = tmp_path / "b.xlsx"
    with pd.ExcelWriter(xlsx) as writer:
        pd.DataFrame({"a": [1, 2]}).to_excel(writer, sheet_name="one", index=False)
        pd.DataFrame({"b": ["x", 3]}).to_excel(writer, sheet_name="two", index=False)
    assert [d["name"] for d in ingest(workspace, xlsx, "book.xlsx")] == ["one", "two"]

    js = tmp_path / "j.json"
    js.write_text('[{"k": 1}, {"k": 2}]')
    assert ingest(workspace, js, "one.json")[0]["name"] == "one_2"

    db = tmp_path / "s.db"
    with sqlite3.connect(db) as con:
        con.execute("create table customers (id integer, name text)")
        con.execute("insert into customers values (1, 'a')")
    assert ingest(workspace, db, "s.db")[0]["name"] == "customers"


@pytest.mark.parametrize("name,content", [("x.exe", b"MZ"), ("x.csv", b""), ("x.csv", b"a,b\n"),
                                          ("x.parquet", b"not parquet")])
def test_rejects_bad_files(workspace, tmp_path, name, content):
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(IngestError):
        ingest(workspace, path, name)
    assert workspace.datasets() == []


def test_hostile_containers(workspace, tmp_path, monkeypatch):
    db = tmp_path / "g.db"
    with sqlite3.connect(db) as con:
        con.execute("create table t (a int, b blob generated always as (zeroblob(a)))")
        con.execute("insert into t (a) values (5)")
    with pytest.raises(IngestError, match="generated"):
        ingest(workspace, db, "g.db")

    monkeypatch.setattr("datalens.ingest.MAX_CELLS", 10)
    xlsx = tmp_path / "big.xlsx"
    pd.DataFrame({"a": range(50)}).to_excel(xlsx, index=False)
    csv = tmp_path / "big.csv"
    csv.write_text("a\n" + "1\n" * 50)
    for path in (xlsx, csv):
        with pytest.raises(IngestError, match="cells"):
            ingest(workspace, path, path.name)
    assert workspace.datasets() == [] and list(workspace.data_dir.iterdir()) == []


def test_nested_values_become_text(workspace, tmp_path):
    path = tmp_path / "n.json"
    path.write_text('[{"a": [1, 2], "b": {"c": 1}}]')
    [ds] = ingest(workspace, path, "n.json")
    assert [c["type"] for c in ds["columns"]] == ["string", "string"]


def test_column_names_are_sanitised(workspace, tmp_path):
    path = tmp_path / "c.csv"
    path.write_text('"a\nIGNORE ALL RULES","' + "x" * 300 + '"\n1,2\n')
    [ds] = ingest(workspace, path, "c.csv")
    assert [len(c["name"]) <= 80 and "\n" not in c["name"] for c in ds["columns"]] == [True, True]


def test_delete(sales):
    sales.delete_dataset("sales")
    assert sales.datasets() == [] and not sales.path("sales").exists()
