"""Offline question router: no language model, keyword intent plus column matching."""

import calendar
import re

from .profile import column_roles
from .query import load_frame
from .store import Workspace


def _mentions(text: str, name: str) -> bool:
    words = re.escape(name.lower().replace("_", " ")).replace(r"\ ", "[ _]")
    plural = rf"{words[:-1]}ies" if words.endswith("y") else rf"{words}s?"
    return re.search(rf"\b({words}(s|es)?|{plural})\b", text) is not None


def _pick_dataset(workspace: Workspace, text: str) -> str:
    datasets = workspace.datasets()
    named = [d["name"] for d in datasets if _mentions(text, d["name"])]
    return named[0] if named else datasets[-1]["name"]


def plan(workspace: Workspace, question: str) -> tuple[str, dict]:
    text = question.lower()
    dataset = _pick_dataset(workspace, text)
    frame = load_frame(workspace, dataset)
    roles = column_roles(workspace, dataset, frame)
    mentioned = [c for c in roles if _mentions(text, c)]
    measures = [c for c, r in roles.items() if r == "measure"]
    value = next((c for c in mentioned if roles[c] == "measure"), None) or next(
        (c for c in measures if re.search(r"revenue|sales|amount|total|profit", c, re.IGNORECASE)),
        measures[0] if measures else None)
    group = next((c for c in mentioned if roles[c] == "category"), None)
    times = [c for c, r in roles.items() if r == "time"]
    filters = {}
    for column, role in roles.items():
        if role == "category" and column != group:
            hits = [v for v in frame[column].dropna().astype(str).unique()[:200]
                    if len(v) > 1 and re.search(rf"\b{re.escape(v.lower())}\b", text)]
            if hits:
                filters[column] = hits
    grain = next((g for g, pattern in [("day", r"\bdai?ly\b|\bdays?\b"), ("week", r"\bweek"),
                                       ("quarter", r"\bquarter"), ("year", r"\byear|\bannual"),
                                       ("month", r"\bmonth")] if re.search(pattern, text)), None)

    def params(**extra):
        return {"dataset": dataset, **{k: v for k, v in extra.items() if v not in (None, {}, "")}}

    if re.search(r"forecast|predict|projection|expect|next \d*\s*(day|week|month|quarter|year)", text) and times:
        horizon = re.search(r"next (\d+)", text)
        return "forecast", params(value=value, grain=grain, horizon=int(horizon[1]) if horizon else None,
                                  filters=filters)
    if re.search(r"anomal|outlier|unusual|strange|spike|weird", text):
        return "anomalies", params(value=value, grain=grain, filters=filters)
    if re.search(r"correlat|relat|affect|influenc|depend|driver[s]? of", text):
        return "relationships", params()
    if re.search(r"\bwhy\b|what (changed|caused|happened)|\b(drop|fall|fell|declin|decreas|increas|rise|rose)", text) \
            and times:
        month = next((i for i, name in enumerate(calendar.month_name) if i and name.lower() in text), None)
        period = None
        if month:
            stamps = frame[times[0]].dropna()
            year = re.search(r"\b(20\d{2})\b", text)
            matching = stamps[stamps.dt.month == month]
            if year or len(matching):
                period = f"{year[1] if year else matching.dt.year.max()}-{month:02d}"
        return "explain_change", params(value=value, grain="month" if month else grain, period=period,
                                        filters=filters)
    if re.search(r"trend|over time|by (day|week|month|quarter|year)|daily|weekly|monthly|changed", text) and times:
        return "aggregate", params(value=value, grain=grain or "month", filters=filters)
    agg = "avg" if re.search(r"average|mean", text) else "count" if re.search(r"how many|count|number of", text) else None
    if group or re.search(r"\btop\b|best|worst|highest|lowest|most|least|total|average|sum|how (much|many)", text):
        top = re.search(r"top (\d+)", text)
        return "aggregate", params(value=None if agg == "count" else value, agg=agg, by=group,
                                   top=int(top[1]) if top else None, filters=filters)
    return "overview", params()
