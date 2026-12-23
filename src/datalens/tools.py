"""Tool registry and the analysis ledger: the only way numbers enter answers and reports."""

import hashlib
import json

from . import analytics
from .analytics import AGGS, GRAINS, AnalysisError
from .query import QueryError, tables_used
from .store import NotFound, Workspace

DATASET = {"type": "string", "description": "Dataset (table) name"}
VALUE = {"type": "string", "description": "Numeric column to analyse"}
TIME = {"type": "string", "description": "Date/time column"}
GRAIN = {"type": "string", "enum": list(GRAINS), "description": "Time period size"}
FILTERS = {"type": "object", "description": "Exact-match filters, e.g. {\"region\": \"East\"}"}


def _tool(fn, description, required=("dataset",), **properties):
    return {"fn": fn, "description": description,
            "schema": {"type": "object", "properties": properties, "required": list(required),
                       "additionalProperties": False}}


TOOLS = {
    "overview": _tool(analytics.overview, "Structure, column roles and data quality of a dataset.",
                      dataset=DATASET),
    "aggregate": _tool(
        analytics.aggregate,
        "Totals, averages or counts. Give `by` to rank groups, or `grain` to get a time trend with a trend test.",
        dataset=DATASET, value=VALUE, agg={"type": "string", "enum": list(AGGS)},
        by={"type": "string", "description": "Column to group by"}, time=TIME, grain=GRAIN,
        top={"type": "integer"}, filters=FILTERS),
    "explain_change": _tool(
        analytics.explain_change,
        "Why a measure rose or fell: compares a period with the one before and finds the segments driving it.",
        dataset=DATASET, value=VALUE, time=TIME, grain=GRAIN,
        period={"type": "string", "description": "e.g. 2025-11; default is the latest complete period"},
        filters=FILTERS),
    "relationships": _tool(analytics.relationships, "Correlations and group differences between variables.",
                           dataset=DATASET),
    "anomalies": _tool(analytics.anomalies, "Unusual periods or rows for a numeric column.",
                       dataset=DATASET, value=VALUE, time=TIME, grain=GRAIN,
                       sensitivity={"type": "number", "description": "Robust z threshold, default 3.5"},
                       filters=FILTERS),
    "forecast": _tool(analytics.forecast, "Backtested forecast of a measure with an uncertainty range.",
                      dataset=DATASET, value=VALUE, time=TIME, grain=GRAIN, horizon={"type": "integer"},
                      filters=FILTERS),
    "sql": _tool(analytics.sql,
                 "Run one read-only DuckDB SELECT over the datasets, for questions the other tools do not cover.",
                 required=("sql",), sql={"type": "string"}, title={"type": "string"}),
}

PYTHON_TYPES = {"string": str, "integer": int, "number": (int, float), "object": dict}


def validate(name: str, params: dict) -> dict:
    if name not in TOOLS:
        raise AnalysisError(f"Unknown tool: {name}")
    if not isinstance(params, dict):
        raise AnalysisError("Parameters must be an object")
    schema = TOOLS[name]["schema"]
    clean = {k: v for k, v in params.items() if v not in (None, "", {})}
    for key in schema["required"]:
        if key not in clean:
            raise AnalysisError(f"Missing parameter: {key}")
    for key, value in clean.items():
        spec = schema["properties"].get(key)
        if spec is None:
            raise AnalysisError(f"Unknown parameter '{key}' for {name}")
        if spec["type"] in ("integer", "number") and isinstance(value, str):
            try:
                value = clean[key] = float(value) if spec["type"] == "number" else int(value)
            except ValueError:
                raise AnalysisError(f"Parameter '{key}' must be a number") from None
        if not isinstance(value, PYTHON_TYPES[spec["type"]]):
            raise AnalysisError(f"Parameter '{key}' must be of type {spec['type']}")
        if "enum" in spec and value not in spec["enum"]:
            raise AnalysisError(f"Parameter '{key}' must be one of {spec['enum']}")
    return clean


def _execute(workspace: Workspace, name: str, params: dict):
    try:
        output = TOOLS[name]["fn"](workspace, **params)
    except (QueryError, NotFound) as exc:
        raise AnalysisError(str(exc)) from exc
    used = [params["dataset"]] if "dataset" in params else tables_used(workspace, params["sql"])
    fingerprints = {n: workspace.dataset(n)["sha256"] for n in used}
    canonical = json.dumps(output, sort_keys=True, default=str)
    return output, fingerprints, hashlib.sha256(canonical.encode()).hexdigest()


def run(workspace: Workspace, name: str, params: dict) -> dict:
    """Run a tool and record it. Returns the result with its ledger id."""
    params = validate(name, params)
    output, fingerprints, digest = _execute(workspace, name, params)
    analysis_id = workspace.add_analysis(name, params, fingerprints, output, digest)
    return {"id": analysis_id, "tool": name, "params": params, **output}


def replay(workspace: Workspace, analysis_id: str) -> dict:
    """Re-run a recorded analysis and say whether it still gives the same answer."""
    record = workspace.analysis(analysis_id)
    current = {d["name"]: d["sha256"] for d in workspace.datasets()}
    changed = [n for n, sha in record["datasets"].items() if current.get(n) != sha]
    if changed:
        return {"reproduced": False, "reason": f"Data changed or removed: {', '.join(changed)}"}
    _, _, digest = _execute(workspace, record["tool"], record["params"])
    same = digest == record["result_hash"]
    return {"reproduced": same, "reason": "Identical result" if same else "Same data, different result"}
