"""Workspace persistence: SQLite for metadata, one immutable Parquet file per dataset."""

import json
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
  name TEXT PRIMARY KEY, title TEXT, source TEXT, rows INTEGER, columns TEXT,
  sha256 TEXT, notes TEXT, created REAL);
CREATE TABLE IF NOT EXISTS analyses (
  id TEXT PRIMARY KEY, tool TEXT, params TEXT, datasets TEXT, result TEXT,
  result_hash TEXT, created REAL);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT, content TEXT, meta TEXT, created REAL);
"""


class NotFound(LookupError):
    pass


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.data_dir = self.root / "datasets"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._db = self.root / "meta.sqlite"
        with self._connect() as con:
            con.executescript(SCHEMA)

    def _connect(self):
        con = sqlite3.connect(self._db, timeout=10)
        con.row_factory = sqlite3.Row
        return closing(con)

    def _exec(self, sql: str, args=()) -> list[dict]:
        with self._connect() as con, con:
            return [dict(r) for r in con.execute(sql, args).fetchall()]

    # datasets
    def path(self, name: str) -> Path:
        return self.data_dir / f"{name}.parquet"

    def datasets(self) -> list[dict]:
        return [_decode(r, "columns", "notes") for r in self._exec("SELECT * FROM datasets ORDER BY created")]

    def dataset(self, name: str) -> dict:
        rows = self._exec("SELECT * FROM datasets WHERE name=?", (name,))
        if not rows:
            raise NotFound(f"Unknown dataset: {name}")
        return _decode(rows[0], "columns", "notes")

    def add_dataset(self, name, title, source, rows, columns, sha256, notes) -> dict:
        self._exec(
            "INSERT INTO datasets VALUES (?,?,?,?,?,?,?,?)",
            (name, title, source, rows, json.dumps(columns), sha256, json.dumps(notes), time.time()),
        )
        return self.dataset(name)

    def delete_dataset(self, name: str) -> None:
        self.dataset(name)
        self._exec("DELETE FROM datasets WHERE name=?", (name,))
        self.path(name).unlink(missing_ok=True)

    # analysis ledger
    def add_analysis(self, tool, params, datasets, result, result_hash) -> str:
        analysis_id = uuid.uuid4().hex[:12]
        self._exec(
            "INSERT INTO analyses VALUES (?,?,?,?,?,?,?)",
            (analysis_id, tool, json.dumps(params), json.dumps(datasets), json.dumps(result), result_hash,
             time.time()),
        )
        return analysis_id

    def analysis(self, analysis_id: str) -> dict:
        rows = self._exec("SELECT * FROM analyses WHERE id=?", (analysis_id,))
        if not rows:
            raise NotFound(f"Unknown analysis: {analysis_id}")
        return _decode(rows[0], "params", "datasets", "result")

    def analyses(self, limit: int = 100) -> list[dict]:
        rows = self._exec("SELECT * FROM analyses ORDER BY created DESC LIMIT ?", (limit,))
        return [_decode(r, "params", "datasets", "result") for r in rows]

    # chat history
    def add_message(self, role: str, content: str, meta: dict | None = None) -> None:
        self._exec(
            "INSERT INTO messages (role, content, meta, created) VALUES (?,?,?,?)",
            (role, content, json.dumps(meta or {}), time.time()),
        )

    def messages(self, limit: int = 50) -> list[dict]:
        rows = self._exec("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,))
        return [_decode(r, "meta") for r in reversed(rows)]

    def clear_messages(self) -> None:
        self._exec("DELETE FROM messages")


def _decode(row: dict, *keys: str) -> dict:
    for key in keys:
        row[key] = json.loads(row[key])
    return row
