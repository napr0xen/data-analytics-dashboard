"""Turn an uploaded file into typed, immutable Parquet datasets."""

import hashlib
import os
import re
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

import duckdb
import pandas as pd

from .store import Workspace

MAX_BYTES = 200 * 1024 * 1024
MAX_XLSX_UNPACKED = 500 * 1024 * 1024
MAX_COLUMNS = 500
MAX_CELLS = 5_000_000
MAX_SQLITE_VALUE = 10 * 1024 * 1024
SQLITE_SECONDS = 30
MAX_TEXT_BYTES = 300 * 1024 * 1024
INGEST_SECONDS = 120
SUPPORTED = {".csv", ".tsv", ".txt", ".json", ".jsonl", ".ndjson", ".parquet", ".xlsx", ".db", ".sqlite", ".sqlite3"}


class IngestError(ValueError):
    pass


def quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


INTEGERS = {f"{u}{t}" for u in ("", "U") for t in ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT")}


def kind_of(duck_type: str) -> str:
    """Classify exact scalar types; anything else (nested, blob, interval) is 'other'."""
    t = duck_type.upper()
    if t in INTEGERS:
        return "integer"
    if t in ("DOUBLE", "FLOAT", "REAL") or (t.startswith("DECIMAL(") and t.endswith(")")):
        return "number"
    if t in ("DATE", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE", "TIMESTAMP_S", "TIMESTAMP_MS", "TIMESTAMP_NS"):
        return "datetime"
    if t == "BOOLEAN":
        return "boolean"
    return "string" if t == "VARCHAR" else "other"


def clean_names(names: list[str]) -> list[str]:
    """Column names come from the file: drop control characters, cap the length, keep them unique."""
    out, seen = [], set()
    for i, raw in enumerate(names):
        base = " ".join("".join(c if c.isprintable() else " " for c in raw).split())[:80] or f"column_{i + 1}"
        name, n = base, 2
        while name.lower() in seen:
            name, n = f"{base}_{n}", n + 1
        seen.add(name.lower())
        out.append(name)
    return out


def table_name(workspace: Workspace, raw: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_")[:48] or "dataset"
    if base[0].isdigit():
        base = f"t_{base}"
    taken = {d["name"] for d in workspace.datasets()}
    name, n = base, 2
    while name in taken or workspace.path(name).exists():
        name, n = f"{base}_{n}", n + 1
    return name


def ingest(workspace: Workspace, path: Path, filename: str) -> list[dict]:
    """Load `path` (originally called `filename`) and return the datasets created."""
    suffix = Path(filename).suffix.lower()
    stem = Path(filename).stem
    if suffix not in SUPPORTED:
        raise IngestError(f"Unsupported file type '{suffix or filename}'. Supported: {', '.join(sorted(SUPPORTED))}")
    if path.stat().st_size > MAX_BYTES:
        raise IngestError(f"File is larger than {MAX_BYTES // 1024 // 1024} MB")
    if path.stat().st_size == 0:
        raise IngestError("File is empty")

    with closing(duckdb.connect(config={"memory_limit": "1GB"})) as con:
        timer = threading.Timer(INGEST_SECONDS, con.interrupt)
        timer.start()
        try:
            if suffix == ".xlsx":
                frames = _excel(path, stem)
            elif suffix in {".db", ".sqlite", ".sqlite3"}:
                frames = _sqlite(path)
            else:
                frames = [(stem, _reader(path, suffix))]
            created = []
            for title, source in frames:
                if isinstance(source, pd.DataFrame):
                    con.register("incoming", source)
                    source = "incoming"
                created.append(_store(workspace, con, source, title, filename))
        except IngestError:
            raise
        except Exception as exc:  # parser errors come from three libraries
            raise IngestError(f"Could not read {filename}: {str(exc).splitlines()[0][:300]}") from exc
        finally:
            timer.cancel()
    if not created:
        raise IngestError("No non-empty tables found in the file")
    return created


def _reader(path: Path, suffix: str) -> str:
    file = literal(str(path))
    if suffix == ".parquet":
        return f"read_parquet({file})"
    if suffix in {".json", ".jsonl", ".ndjson"}:
        return f"read_json_auto({file})"
    return f"read_csv({file}, sample_size=-1, header=true)"


def _bounded_frame(header: list, rows, budget: list[int]) -> pd.DataFrame:
    """Build a frame from an untrusted row stream, stopping at the shared cell budget."""
    if len(header) > MAX_COLUMNS:
        raise IngestError(f"More than {MAX_COLUMNS} columns")
    data, width, text = [], max(len(header), 1), 0
    for row in rows:
        data.append(row)
        width = max(width, len(row))
        if width > MAX_COLUMNS:
            raise IngestError(f"More than {MAX_COLUMNS} columns")
        if len(data) * width > budget[0]:  # charged at the padded size the frame will have
            raise IngestError(f"File holds more than {MAX_CELLS:,} cells")
        text += sum(len(v) for v in row if isinstance(v, (str, bytes)))
        if text > budget[1]:
            raise IngestError("File holds too much text")
    budget[0] -= len(data) * width
    budget[1] -= text
    names, seen = [], set()
    for i in range(width):
        value = header[i] if i < len(header) else None
        name = base = str(value).strip() if value not in (None, "") else f"column_{i + 1}"
        n = 2
        while name.lower() in seen:
            name, n = f"{base}_{n}", n + 1
        seen.add(name.lower())
        names.append(name)
    frame = pd.DataFrame([[*row, *[None] * (width - len(row))] for row in data], columns=names)
    frame = frame.dropna(how="all").dropna(axis=1, how="all")
    for column in frame.columns[frame.dtypes == object]:
        frame[column] = frame[column].map(lambda v: None if pd.isna(v) else str(v))
    return frame


def _excel(path: Path, stem: str):
    import zipfile

    import openpyxl

    with zipfile.ZipFile(path) as archive:
        if sum(i.file_size for i in archive.infolist()) > MAX_XLSX_UNPACKED:
            raise IngestError("Workbook expands to more than 500 MB")
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out, budget = [], [MAX_CELLS, MAX_TEXT_BYTES]
    try:
        for sheet in book.worksheets:
            sheet.reset_dimensions()  # the declared size is attacker-controlled
            rows = sheet.iter_rows(values_only=True)
            header = next(rows, None)
            if header is None:
                continue
            frame = _bounded_frame(list(header), rows, budget)
            if not frame.empty:
                out.append((sheet.title if len(book.worksheets) > 1 else stem, frame))
    finally:
        book.close()
    return out


def _deny_functions(action, *_):
    denied = {sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
    return sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK


def _sqlite(path: Path):
    frames, budget = [], [MAX_CELLS, MAX_TEXT_BYTES]
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as source:
        source.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_SQLITE_VALUE)
        source.execute("PRAGMA trusted_schema=OFF")
        deadline = time.monotonic() + SQLITE_SECONDS
        source.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        # SQLite's own classification; views, virtual and shadow tables are skipped.
        tables = [r[1] for r in source.execute("PRAGMA table_list")
                  if r[0] == "main" and r[2] == "table" and not r[1].startswith("sqlite_")]
        for name in tables:
            columns = source.execute(f"PRAGMA table_xinfo({quote(name)})").fetchall()
            if any(c[6] for c in columns):  # generated or hidden columns evaluate file-supplied SQL
                raise IngestError(f"Table '{name}' uses generated columns, which are not supported")
            source.set_authorizer(_deny_functions)
            cursor = source.execute(f"SELECT * FROM {quote(name)}")
            frame = _bounded_frame([c[0] for c in cursor.description], cursor, budget)
            source.set_authorizer(None)
            if not frame.empty:
                frames.append((name, frame))
    return frames


NUMERIC_TEXT = r"^\s*-?[$€£₹]?\s*-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?\s*%?\s*$"
DATE_FORMATS = ["%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d %b %Y", "%b %d, %Y", "%b %Y"]


def _coercions(con, source: str, columns: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """Retype text columns that are really numbers or dates; report every change."""
    exprs, notes = [], []
    for (name, duck_type), safe in zip(columns, clean_names([c[0] for c in columns])):
        col = quote(name)
        expr = col
        if kind_of(duck_type) == "other":
            expr = f"CAST({col} AS VARCHAR)"
            notes.append(f"'{name}': {duck_type[:40]} values are stored as text")
        if kind_of(duck_type) == "string":
            total = con.execute(f"SELECT count({col}) FROM {source}").fetchone()[0]
            if total:
                numeric = con.execute(
                    f"SELECT count(*) FROM {source} WHERE regexp_full_match(CAST({col} AS VARCHAR), ?)",
                    [NUMERIC_TEXT]).fetchone()[0]
                leading_zero = con.execute(
                    f"SELECT count(*) FROM {source} WHERE regexp_full_match(CAST({col} AS VARCHAR), '0\\d+')"
                ).fetchone()[0]
                if numeric == total and not leading_zero:
                    expr = f"TRY_CAST(regexp_replace(CAST({col} AS VARCHAR), '[$€£₹,%\\s]', '', 'g') AS DOUBLE)"
                    notes.append(f"'{name}': converted formatted text to numbers")
                else:
                    matches = [
                        f for f in DATE_FORMATS
                        if con.execute(
                            f"SELECT count(try_strptime(CAST({col} AS VARCHAR), ?)) FROM {source}", [f]
                        ).fetchone()[0] == total
                    ]
                    if matches:
                        expr = f"CAST(try_strptime(CAST({col} AS VARCHAR), {literal(matches[0])}) AS DATE)"
                        note = f"'{name}': parsed text as dates using {matches[0]}"
                        if len(matches) > 1:
                            note += " (ambiguous: day/month order assumed, please check)"
                        notes.append(note)
        exprs.append(f"{expr} AS {quote(safe)}")
    return exprs, notes


def _store(workspace: Workspace, con, source: str, title: str, filename: str) -> dict:
    columns = [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()]
    if len(columns) > MAX_COLUMNS:
        raise IngestError(f"More than {MAX_COLUMNS} columns")
    limit = MAX_CELLS // len(columns)
    counted = con.execute(f"SELECT count(*) FROM (SELECT 1 FROM {source} LIMIT {limit + 1})").fetchone()[0]
    if counted > limit:
        raise IngestError(f"'{title}' holds more than {MAX_CELLS:,} cells")
    exprs, notes = _coercions(con, source, columns)
    with tempfile.TemporaryDirectory(dir=workspace.root) as tmp:
        target = Path(tmp) / "data.parquet"
        con.execute(f"COPY (SELECT {', '.join(exprs)} FROM {source}) TO {literal(str(target))} (FORMAT parquet)")
        parquet = f"read_parquet({literal(str(target))})"
        rows = con.execute(f"SELECT count(*) FROM {parquet}").fetchone()[0]
        if rows == 0:
            raise IngestError(f"'{title}' has no data rows")
        schema = [{"name": r[0], "type": kind_of(r[1])}
                  for r in con.execute(f"DESCRIBE SELECT * FROM {parquet}").fetchall()]
        text = [f"coalesce(sum(strlen({quote(c['name'])})), 0)" for c in schema if c["type"] == "string"]
        if text and con.execute(f"SELECT {' + '.join(text)} FROM {parquet}").fetchone()[0] > MAX_TEXT_BYTES:
            raise IngestError(f"'{title}' holds too much text to load safely")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        while True:
            name = table_name(workspace, title)
            try:
                os.link(target, workspace.path(name))  # atomic, never overwrites
                break
            except FileExistsError:
                continue
    return workspace.add_dataset(name, title, filename, rows, schema, digest, notes)


