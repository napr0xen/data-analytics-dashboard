"""Automated data understanding: column roles, statistics, quality warnings, suggested questions."""

import re

import numpy as np
import pandas as pd

from .query import jsonable, load_frame
from .store import Workspace

ID_NAME = re.compile(r"(^|_| )(id|uuid|key|code|zip|postcode|phone)$", re.IGNORECASE)
RATE_NAME = re.compile(r"(rate|ratio|pct|percent|discount|price|score|age|temperature|margin)", re.IGNORECASE)


def role_of(series: pd.Series, name: str, kind: str, rows: int) -> str:
    distinct = series.nunique()
    if kind == "datetime":
        return "time"
    if kind == "boolean":
        return "category"
    if ID_NAME.search(name) and distinct > 0.5 * rows:
        return "id"
    if kind in ("number", "integer"):
        if kind == "integer" and re.search(r"(year|month|day|quarter|week)$", name, re.IGNORECASE):
            return "category"
        return "measure"
    if distinct <= max(50, 0.05 * rows):
        return "category"
    if distinct > 0.95 * rows and series.dropna().astype(str).str.len().mean() < 40:
        return "id"
    return "text"


def aggregation_for(column: str) -> str:
    """Summing a price or a rate is meaningless; average those."""
    return "avg" if RATE_NAME.search(column) else "sum"


def main_measure(measures: list[str]) -> str | None:
    """The measure a person most likely means: a money-like total, else the first one."""
    named = (m for m in measures if aggregation_for(m) == "sum"
             and re.search(r"revenue|sales|amount|total|profit", m, re.IGNORECASE))
    return next(named, measures[0] if measures else None)


def column_roles(workspace: Workspace, name: str, frame: pd.DataFrame | None = None) -> dict[str, str]:
    dataset = workspace.dataset(name)
    frame = load_frame(workspace, name) if frame is None else frame
    return {c["name"]: role_of(frame[c["name"]], c["name"], c["type"], len(frame)) for c in dataset["columns"]}


def profile(workspace: Workspace, name: str) -> dict:
    dataset = workspace.dataset(name)
    frame = load_frame(workspace, name)
    rows = len(frame)
    columns, warnings = [], []
    for meta in dataset["columns"]:
        col, kind = meta["name"], meta["type"]
        series = frame[col]
        present = series.dropna()
        role = role_of(series, col, kind, rows)
        info = {"name": col, "type": kind, "role": role, "missing": int(series.isna().sum()),
                "distinct": int(present.nunique())}
        if role == "measure" and len(present):
            values = present.astype(float)
            q1, median, q3 = np.percentile(values, [25, 50, 75])
            spread = q3 - q1
            outliers = int(((values < q1 - 3 * spread) | (values > q3 + 3 * spread)).sum()) if spread else 0
            counts, edges = np.histogram(values, bins=min(20, max(1, info["distinct"])))
            info.update(min=jsonable(values.min()), max=jsonable(values.max()), mean=jsonable(values.mean()),
                        median=jsonable(median), std=jsonable(values.std()), outliers=outliers,
                        histogram={"counts": counts.tolist(), "edges": [round(float(e), 6) for e in edges]})
            if outliers:
                warnings.append(f"'{col}' has {outliers} extreme values (beyond 3×IQR).")
        elif role == "time" and len(present):
            info.update(min=jsonable(present.min().to_pydatetime()), max=jsonable(present.max().to_pydatetime()))
        elif len(present):
            top = present.astype(str).value_counts().head(8)
            info["top"] = [{"value": v, "count": int(c)} for v, c in top.items()]
        if info["missing"]:
            share = info["missing"] / rows
            warnings.append(f"'{col}' is missing {info['missing']} values ({share:.1%}).")
        if info["distinct"] <= 1:
            warnings.append(f"'{col}' has a single value and carries no information.")
        columns.append(info)

    duplicates = int(frame.duplicated().sum())
    if duplicates:
        warnings.append(f"{duplicates} fully duplicated rows.")
    warnings.extend(dataset["notes"])
    preview = [[jsonable(v.to_pydatetime() if isinstance(v, pd.Timestamp) else (None if pd.isna(v) else v))
                for v in row] for row in frame.head(20).astype(object).itertuples(index=False, name=None)]
    return {"name": name, "title": dataset["title"], "rows": rows, "duplicates": duplicates,
            "sha256": dataset["sha256"], "columns": columns, "warnings": warnings,
            "preview": {"columns": [c["name"] for c in columns], "rows": preview},
            "suggestions": suggestions(columns)}


def suggestions(columns: list[dict]) -> list[str]:
    def pick(role):
        return [c["name"] for c in columns if c["role"] == role]

    measures, categories, times = pick("measure"), pick("category"), pick("time")
    out = []
    if measures:
        main = main_measure(measures)
        if times:
            out += [f"How has {main} changed over time?", f"Why did {main} change in the most recent month?",
                    f"Forecast {main} for the next 3 months", f"Are there unusual days in {main}?"]
        if categories:
            out.append(f"Which {categories[0]} has the highest {main}?")
    if len(measures) > 1:
        out.append("Which variables are related to each other?")
    return out or ["Describe this dataset"]
