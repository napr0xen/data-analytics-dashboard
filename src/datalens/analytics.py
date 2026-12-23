"""Deterministic analyses. Each returns the same shape: title, findings, caveats, method, table, chart."""

import itertools

import numpy as np
import pandas as pd
from scipy import stats

from .profile import aggregation_for, column_roles, main_measure, profile
from .query import jsonable, load_frame, run_query
from .store import Workspace

GRAINS = {"day": "D", "week": "W-SUN", "month": "M", "quarter": "Q", "year": "Y"}
SEASON = {"day": 7, "week": 52, "month": 12, "quarter": 4}
AGGS = ("sum", "avg", "count", "min", "max", "median")


class AnalysisError(ValueError):
    pass


def result(title, findings, table_columns, table_rows, method, caveats=(), chart=None) -> dict:
    return {"title": title, "findings": list(findings), "caveats": list(caveats), "method": method,
            "table": {"columns": list(table_columns), "rows": [[clean(v) for v in r] for r in table_rows]},
            "chart": chart}


def clean(value):
    if value is None or (not isinstance(value, (list, dict, str)) and pd.isna(value)):
        return None
    if isinstance(value, np.generic):
        value = value.item()
    value = jsonable(value)
    return float(f"{value:.10g}") if isinstance(value, float) else value


def fmt(number) -> str:
    if number is None or not np.isfinite(number):
        return "n/a"
    if number == int(number) and abs(number) < 1e15:
        return f"{int(number):,}"
    return f"{number:,.2f}" if abs(number) >= 1 else f"{number:.3g}"


class Data:
    """A dataset with validated column lookups."""

    def __init__(self, ws: Workspace, name: str):
        self.frame = load_frame(ws, name)
        self.roles = column_roles(ws, name, self.frame)
        self.types = {c["name"]: c["type"] for c in ws.dataset(name)["columns"]}
        self.name = name

    def column(self, name: str | None, kind: str) -> str:
        allowed = {
            "numeric": [c for c, t in self.types.items() if t in ("number", "integer")],
            "time": [c for c, t in self.types.items() if t == "datetime"],
            "any": list(self.types),
        }[kind]
        if name is None:
            preferred = [c for c in allowed if kind == "time" or self.roles[c] == "measure"]
            if not preferred:
                raise AnalysisError(f"'{self.name}' has no {kind} column")
            return preferred[0] if kind == "time" else main_measure(preferred)
        match = next((c for c in allowed if c.lower() == name.lower()), None)
        if match is None:
            raise AnalysisError(f"'{name}' is not a {kind} column. Choose one of: {', '.join(allowed) or 'none'}")
        return match

    def filtered(self, filters: dict | None) -> pd.DataFrame:
        frame = self.frame
        for key, wanted in (filters or {}).items():
            column = self.column(key, "any")
            values = [str(v).lower() for v in (wanted if isinstance(wanted, list) else [wanted])]
            frame = frame[frame[column].astype(str).str.lower().isin(values)]
        if frame.empty:
            raise AnalysisError("No rows match the filters")
        return frame


def _agg(grouped, agg: str):
    return grouped.agg({"avg": "mean"}.get(agg, agg))


def _auto_grain(times: pd.Series) -> str:
    days = (times.max() - times.min()).days
    return "day" if days <= 62 else "week" if days <= 200 else "month" if days <= 2000 else "year"


def time_series(frame, time, value, agg, grain) -> tuple[pd.Series, list[str]]:
    """Aggregate by period, dropping partial first/last periods so they are never compared to full ones."""
    frame = frame.dropna(subset=[time])
    if frame.empty:
        raise AnalysisError(f"'{time}' has no dates")
    stamps = pd.to_datetime(frame[time])
    if stamps.dt.tz is not None:
        stamps = stamps.dt.tz_localize(None)
    periods = stamps.dt.to_period(GRAINS[grain])
    series = _agg(frame[value].groupby(periods), agg).sort_index()
    full = pd.period_range(series.index.min(), series.index.max(), freq=GRAINS[grain])
    caveats = []
    gaps = len(full) - len(series)
    series = series.reindex(full)
    if gaps:
        caveats.append(f"{gaps} {grain}(s) have no rows; " + ("treated as zero." if agg in ("sum", "count")
                                                              else "interpolated."))
        series = series.fillna(0) if agg in ("sum", "count") else series.interpolate()
    days = pd.Series(stamps.dt.normalize().unique()).sort_values()
    step = days.diff().median() if len(days) > 1 else pd.Timedelta(days=1)
    if len(series) > 1 and stamps.max().normalize() + step <= series.index[-1].end_time.normalize():
        caveats.append(f"The last {grain} ({series.index[-1]}) is incomplete and was excluded.")
        series = series.iloc[:-1]
    if len(series) > 1 and stamps.min().normalize() - step >= series.index[0].start_time:
        caveats.append(f"The first {grain} ({series.index[0]}) is incomplete and was excluded.")
        series = series.iloc[1:]
    return series.astype(float), caveats


def overview(ws: Workspace, dataset: str) -> dict:
    p = profile(ws, dataset)
    by_role = {}
    for c in p["columns"]:
        by_role.setdefault(c["role"], []).append(c["name"])
    findings = [f"{p['rows']:,} rows and {len(p['columns'])} columns."]
    findings += [f"{role.title()} columns: {', '.join(names)}." for role, names in by_role.items()]
    for c in p["columns"]:
        if c["role"] == "time" and "min" in c:
            findings.append(f"'{c['name']}' runs from {c['min'][:10]} to {c['max'][:10]}.")
    rows = [[c["name"], c["type"], c["role"], c["missing"], c["distinct"], c.get("min"), c.get("max"),
             c.get("mean")] for c in p["columns"]]
    return result(f"Overview of {p['title']}", findings,
                  ["column", "type", "role", "missing", "distinct", "min", "max", "mean"], rows,
                  "Column roles are inferred from types and cardinality.", p["warnings"])


def aggregate(ws, dataset, value=None, agg=None, by=None, time=None, grain=None, top=15, filters=None) -> dict:
    data = Data(ws, dataset)
    if agg == "count" and value is None:
        value = next(iter(data.types))
    else:
        value = data.column(value, "any" if agg == "count" else "numeric")
    agg = agg or aggregation_for(value)
    label = f"{ {'sum': 'Total', 'avg': 'Average'}.get(agg, agg.title()) } {value}" if agg != "count" else "Row count"
    frame = data.filtered(filters)
    method = f"{agg} of {value}" + (f" filtered by {filters}" if filters else "")

    if by is not None and grain:
        raise AnalysisError("Use `by` to rank groups or `grain` for a trend, not both; use sql for a grouped trend")
    if grain or (time and by is None):
        time = data.column(time, "time")
        grain = grain or _auto_grain(pd.to_datetime(frame[time].dropna()))
        series, caveats = time_series(frame, time, value, agg, grain)
        labels = [str(i) for i in series.index]
        peak = (f"{label} peaked in {series.idxmax()} at {fmt(series.max())} and was lowest in "
                f"{series.idxmin()} at {fmt(series.min())}.")
        findings = [peak]
        if len(series) > 2:
            first, last = series.iloc[0], series.iloc[-1]
            change = f" ({(last - first) / abs(first):+.1%})" if first else ""
            findings.append(f"From {labels[0]} to {labels[-1]} it went from {fmt(first)} to {fmt(last)}{change}.")
            trend = stats.kendalltau(np.arange(len(series)), series.values)
            if trend.pvalue < 0.05:
                word = "upward" if trend.statistic > 0 else "downward"
                findings.append(f"There is a statistically clear {word} trend (Kendall tau {trend.statistic:.2f}).")
            else:
                findings.append("There is no statistically clear monotonic trend.")
        return result(f"{label} by {grain}", findings, [grain, value], list(zip(labels, series.values)),
                      method + f" per {grain}; Kendall tau trend test.", caveats,
                      {"type": "line", "x": labels, "series": [{"name": label, "data": [clean(v) for v in series]}]})

    if by is None:
        total = _agg(frame[value], agg)
        return result(label, [f"{label}: {fmt(total)} across {len(frame):,} rows."], [label], [[total]], method)

    by = data.column(by, "any")
    grouped = _agg(frame.groupby(by, dropna=False)[value], agg).sort_values(ascending=False)
    shown = grouped.head(max(1, min(int(top), 100)))
    labels = [str(clean(i)) for i in shown.index]
    findings = [f"{labels[0]} has the highest {label.lower()}: {fmt(shown.iloc[0])}."]
    if len(grouped) > 1:
        findings.append(f"{clean(grouped.index[-1])!s} has the lowest: {fmt(grouped.iloc[-1])}.")
    if agg in ("sum", "count") and grouped.sum() and (grouped >= 0).all():
        findings.append(f"{labels[0]} accounts for {shown.iloc[0] / grouped.sum():.1%} of the total.")
    caveats = [f"Showing {len(shown)} of {len(grouped)} groups."] if len(grouped) > len(shown) else []
    return result(f"{label} by {by}", findings, [by, value], list(zip(labels, shown.values)),
                  method + f" grouped by {by}.", caveats,
                  {"type": "bar", "x": labels, "series": [{"name": label, "data": [clean(v) for v in shown]}]})


def explain_change(ws, dataset, value=None, time=None, grain="month", period=None, filters=None) -> dict:
    data = Data(ws, dataset)
    value, time = data.column(value, "numeric"), data.column(time, "time")
    agg = aggregation_for(value)
    frame = data.filtered(filters).dropna(subset=[time])
    series, caveats = time_series(frame, time, value, agg, grain)
    if len(series) < 2:
        raise AnalysisError(f"Need at least two complete {grain}s to explain a change")
    if period:
        try:
            current = pd.Period(period, freq=GRAINS[grain])
        except ValueError as exc:
            raise AnalysisError(f"Could not read period '{period}'") from exc
        if current not in series.index or current == series.index[0]:
            raise AnalysisError(f"Period must be between {series.index[1]} and {series.index[-1]}")
    else:
        current = series.index[-1]
    previous = current - 1
    now, before = series[current], series[previous]
    delta = now - before
    share = f" ({delta / abs(before):+.1%})" if before else ""
    headline = (f"{value} went from {fmt(before)} in {previous} to {fmt(now)} in {current}: "
                f"{'+' if delta >= 0 else ''}{fmt(delta)}{share}.")
    findings = [headline]

    history = series.diff().loc[:current].iloc[:-1].dropna()
    if len(history) >= 6 and history.std():
        z = (delta - history.mean()) / history.std()
        findings.append(f"That change is {'unusual' if abs(z) > 2 else 'within normal variation'} compared with "
                        f"earlier {grain}-to-{grain} changes (z = {z:.1f}).")

    periods = pd.to_datetime(frame[time]).dt.to_period(GRAINS[grain])
    rows, leaders = [], []
    for dim in (c for c, r in data.roles.items() if r == "category"):
        if filters and dim in filters:
            continue
        a = _agg(frame[periods == previous].groupby(dim)[value], agg)
        b = _agg(frame[periods == current].groupby(dim)[value], agg)
        both = pd.concat([a.rename("before"), b.rename("after")], axis=1).fillna(0)
        both["change"] = both.after - both.before
        for segment, r in both.iterrows():
            rows.append([dim, str(segment), r.before, r.after, r.change,
                         r.change / delta if agg == "sum" and delta else None])
        same_way = both.change[np.sign(both.change) == np.sign(delta)]
        if not same_way.empty:
            worst = same_way.abs().idxmax()
            leaders.append((abs(same_way[worst]), dim, str(worst), both.change[worst]))
    rows.sort(key=lambda r: -abs(r[4]))
    chart = None
    if leaders:
        for _, dim, segment, change in sorted(leaders, reverse=True)[:3]:
            part = (f", which accounts for {change / delta:.0%} of the overall change (not {segment}'s own percentage change)"
                    if agg == "sum" and delta else "")
            findings.append(f"Largest driver in {dim}: {segment} changed by {'+' if change >= 0 else ''}{fmt(change)}{part}.")
        top = rows[:10]
        chart = {"type": "bar", "x": [f"{r[0]}: {r[1]}" for r in top],
                 "series": [{"name": f"change in {value}", "data": [clean(r[4]) for r in top]}]}
    caveats.append("Segment breakdowns show where the change happened, not why it happened.")
    return result(f"What changed in {value}: {current} vs {previous}", findings,
                  ["dimension", "segment", str(previous), str(current), "change", "share of change"], rows[:40],
                  f"{agg} per {grain}; change split across each categorical column.", caveats, chart)


def relationships(ws, dataset) -> dict:
    data = Data(ws, dataset)
    measures = [c for c, r in data.roles.items() if r == "measure"][:15]
    categories = [c for c, r in data.roles.items() if r == "category"][:10]
    tests = []
    for a, b in itertools.combinations(measures, 2):
        pair = data.frame[[a, b]].dropna().astype(float)
        if len(pair) < 8 or pair[a].nunique() < 2 or pair[b].nunique() < 2:
            continue
        rho = stats.spearmanr(pair[a], pair[b])
        r = stats.pearsonr(pair[a], pair[b]).statistic
        tests.append(("correlation", a, b, float(rho.statistic), float(r), len(pair), float(rho.pvalue)))
    for cat, measure in itertools.product(categories, measures):
        pair = data.frame[[cat, measure]].dropna()
        groups = [g[measure].astype(float).values for _, g in pair.groupby(cat) if len(g) >= 3]
        if not 2 <= len(groups) <= 50 or pair[measure].nunique() < 2:
            continue
        test = stats.kruskal(*groups)
        everything = np.concatenate(groups)
        total = ((everything - everything.mean()) ** 2).sum()
        eta = sum(len(g) * (g.mean() - everything.mean()) ** 2 for g in groups) / total if total else 0.0
        tests.append(("group difference", cat, measure, float(eta), None, len(everything), float(test.pvalue)))
    if not tests:
        raise AnalysisError("Not enough numeric data to test relationships")

    # Holm correction: many tests are run, so raw p-values would overstate significance.
    order = sorted(range(len(tests)), key=lambda i: tests[i][6])
    adjusted, running = [0.0] * len(tests), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, tests[i][6] * (len(tests) - rank)))
        adjusted[i] = running

    findings = []
    ranked = sorted(zip(tests, adjusted), key=lambda t: -abs(t[0][3]))
    for (kind, a, b, strength, _, n, _), p in ranked:
        if p >= 0.05 or len(findings) >= 6:
            continue
        if kind == "correlation" and abs(strength) >= 0.3:
            word = "strong" if abs(strength) >= 0.7 else "moderate" if abs(strength) >= 0.5 else "weak"
            direction = "rise together" if strength > 0 else "move in opposite directions"
            findings.append(f"{a} and {b} {direction}: {word} correlation (Spearman {strength:.2f}, n={n:,}).")
        elif kind == "group difference" and strength >= 0.06:
            findings.append(f"{b} differs across {a}: {a} explains {strength:.0%} of its variance.")
    if not findings:
        findings = ["No relationship of practical size survived multiple-testing correction."]
    matrix = data.frame[measures].astype(float).corr(method="spearman")
    chart = None
    if len(measures) > 1:
        chart = {"type": "heatmap", "x": measures, "y": measures,
                 "series": [{"name": "Spearman", "data": [
                     [i, j, None if pd.isna(matrix.iat[j, i]) else round(float(matrix.iat[j, i]), 3)]
                     for i in range(len(measures)) for j in range(len(measures))]}]}
    rows = [[k, a, b, s, r, n, p] for (k, a, b, s, r, n, _), p in ranked[:40]]
    return result("Relationships between variables", findings,
                  ["test", "variable", "with", "strength (rho or eta²)", "Pearson r", "n", "adjusted p"], rows,
                  "Spearman and Pearson correlation; Kruskal-Wallis with eta² for categories; Holm correction.",
                  ["Correlation does not show causation."], chart)


def _robust_z(values: np.ndarray) -> np.ndarray:
    centre = np.median(values)
    scale = 1.4826 * np.median(np.abs(values - centre))
    if not scale:
        scale = values.std() or 1.0
    return (values - centre) / scale


def anomalies(ws, dataset, value=None, time=None, grain=None, sensitivity=3.5, filters=None) -> dict:
    data = Data(ws, dataset)
    value = data.column(value, "numeric")
    frame = data.filtered(filters).dropna(subset=[value])
    threshold = max(2.0, float(sensitivity))
    times = [c for c, t in data.types.items() if t == "datetime"]
    if time or times:
        time = data.column(time, "time")
        stamps = pd.to_datetime(frame[time].dropna())
        grain = grain or ("day" if stamps.nunique() > 60 else _auto_grain(stamps))
        series, caveats = time_series(frame, time, value, aggregation_for(value), grain)
        if len(series) < 8:
            raise AnalysisError("Need at least 8 periods to look for anomalies")
        window = {"day": 29, "week": 13, "month": 7}.get(grain, 5)
        expected = series.rolling(window, center=True, min_periods=3).median()
        if grain == "day" and len(series) >= 28:
            weekday = (series - expected).groupby(series.index.day_of_week).median()
            expected = expected + weekday.reindex(series.index.day_of_week).values
        z = pd.Series(_robust_z((series - expected).values.astype(float)), index=series.index)
        flagged = z[z.abs() > threshold].sort_values(key=abs, ascending=False).head(25)
        rows = [[str(i), series[i], expected[i], z[i]] for i in flagged.index]
        findings = [f"{len(rows)} unusual {grain}(s) out of {len(series):,}."]
        findings += [f"{r[0]}: {fmt(r[1])} against an expected {fmt(r[2])} ({r[3]:+.1f} robust z)." for r in rows[:5]]
        chart = {"type": "line", "x": [str(i) for i in series.index],
                 "series": [{"name": value, "data": [clean(v) for v in series]},
                            {"name": "expected", "data": [clean(v) for v in expected], "style": "dashed"}],
                 "points": [[r[0], clean(r[1])] for r in rows]}
        return result(f"Unusual {grain}s in {value}", findings, [grain, value, "expected", "robust z"], rows,
                      f"Rolling median baseline (window {window}), weekday adjustment for daily data, "
                      f"median-absolute-deviation score above {threshold:g}.",
                      [*caveats, "An anomaly is unusual, not necessarily wrong. Check the source records."], chart)

    if len(frame) < 8:
        raise AnalysisError("Need at least 8 rows to look for anomalies")
    z = _robust_z(frame[value].astype(float).values)
    index = np.argsort(-np.abs(z))
    index = [i for i in index if abs(z[i]) > threshold]
    columns = list(data.types)[:8]
    if value not in columns:
        columns.append(value)
    rows = [[*frame.iloc[i][columns].tolist(), z[i]] for i in index[:25]]
    return result(f"Unusual values in {value}", [f"{len(index)} of {len(frame):,} rows are unusual."],
                  [*columns, "robust z"], rows,
                  f"Median-absolute-deviation score above {threshold:g}.",
                  ["Skewed data naturally produces more flags."])


def _forecasters(season: int | None):
    from statsmodels.tsa.holtwinters import ExponentialSmoothing

    def naive(y, h):
        return np.repeat(y[-1], h)

    def mean_recent(y, h):
        return np.repeat(y[-min(len(y), 6):].mean(), h)

    def smoothing(y, h, seasonal=None):
        model = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal=seasonal,
                                     seasonal_periods=season if seasonal else None,
                                     initialization_method="estimated")
        return np.asarray(model.fit().forecast(h))

    models = {"last value": naive, "recent average": mean_recent, "damped trend": smoothing}
    if season:
        models["same period last season"] = lambda y, h: np.resize(y[-season:], h)
        models["Holt-Winters seasonal"] = lambda y, h: smoothing(y, h, "add")
    return models


def forecast(ws, dataset, value=None, time=None, grain="month", horizon=3, filters=None) -> dict:
    data = Data(ws, dataset)
    value, time = data.column(value, "numeric"), data.column(time, "time")
    agg = aggregation_for(value)
    series, caveats = time_series(data.filtered(filters), time, value, agg, grain)
    y = series.values.astype(float)
    n = len(y)
    if n < 8:
        raise AnalysisError(f"Only {n} complete {grain}s of history; at least 8 are needed to forecast responsibly. "
                            "Try a finer grain.")
    requested = max(1, int(horizon))
    horizon = min(requested, max(1, n // 3), 60)
    if horizon < requested:
        caveats.append(f"Horizon limited to {horizon}: {n} periods of history cannot support {requested}.")
    season = SEASON.get(grain)
    if season and n < 2 * season + horizon:
        caveats.append(f"Under two full seasons of history, so seasonality ({season} periods) is not modelled.")
        season = None
    test = max(horizon, min(n // 4, 12))

    # Rolling-origin backtest: every model is judged only on data it did not see.
    scores, errors = {}, {}
    for name, model in _forecasters(season).items():
        errs = []
        for origin in range(n - test, n - horizon + 1):
            if season and name == "Holt-Winters seasonal" and origin < 2 * season:
                continue
            try:
                predicted = model(y[:origin], horizon)
            except (ValueError, np.linalg.LinAlgError):
                continue
            if np.all(np.isfinite(predicted)):
                errs.append(y[origin:origin + horizon] - predicted)
        if errs:
            errors[name] = np.array(errs)
            scores[name] = float(np.abs(errors[name]).mean())
    best = min(scores, key=scores.get)
    predicted = _forecasters(season)[best](y, horizon)
    rmse = np.sqrt((errors[best] ** 2).mean(axis=0))  # per step ahead
    rmse = np.maximum.accumulate(rmse)
    low, high = predicted - 1.28 * rmse, predicted + 1.28 * rmse
    if (y >= 0).all():
        predicted, low, high = (np.maximum(a, 0) for a in (predicted, low, high))

    future = [str(series.index[-1] + i) for i in range(1, horizon + 1)]
    findings = [f"{future[0]}: about {fmt(predicted[0])} (80% range {fmt(low[0])} to {fmt(high[0])})."]
    if horizon > 1:
        findings.append(f"{future[-1]}: about {fmt(predicted[-1])} (80% range {fmt(low[-1])} to {fmt(high[-1])}).")
    scale = np.abs(y[-test:]).mean()
    error_share = f", about {scores[best] / scale:.0%} of typical {value}" if scale else ""
    findings.append(f"Best method in backtest: {best}; average error {fmt(scores[best])}{error_share}.")
    if best != "last value" and scores.get("last value"):
        gain = 1 - scores[best] / scores["last value"]
        findings.append(f"That is {gain:.0%} better than simply repeating the last value.")
    else:
        caveats.append("No model beat simply repeating the last value; treat this forecast as weak.")
    caveats.append("Forecasts assume past patterns continue and cannot anticipate new events.")
    history = [clean(v) for v in series]
    pad = [None] * len(history)
    chart = {"type": "line", "x": [str(i) for i in series.index] + future, "series": [
        {"name": value, "data": history + [None] * horizon},
        {"name": "forecast", "data": pad[:-1] + [history[-1]] + [clean(v) for v in predicted], "style": "dashed"},
        {"name": "80% low", "data": pad[:-1] + [history[-1]] + [clean(v) for v in low], "style": "dotted"},
        {"name": "80% high", "data": pad[:-1] + [history[-1]] + [clean(v) for v in high], "style": "dotted"}]}
    return result(f"Forecast of {value} by {grain}", findings, [grain, "forecast", "80% low", "80% high"],
                  list(zip(future, predicted, low, high)),
                  f"{agg} per {grain}; {len(scores)} methods compared by rolling-origin backtest over the last "
                  f"{test} periods; range from backtest errors.", caveats, chart)


def sql(ws: Workspace, sql: str, title: str = "Query result") -> dict:
    out = run_query(ws, sql, max_rows=500)
    columns, rows = out["columns"], out["rows"]
    findings = [f"The query returned {len(rows):,} {'row' if len(rows) == 1 else 'rows'}."]
    if len(rows) == 1:
        findings = [", ".join(f"{c} = {fmt(v) if isinstance(v, (int, float)) else v}"
                              for c, v in zip(columns, rows[0])) + "."]
    chart = None
    if len(columns) >= 2 and 1 < len(rows) <= 200:
        numeric = [i for i in range(1, len(columns))
                   if all(isinstance(r[i], (int, float)) or r[i] is None for r in rows)]
        if numeric and isinstance(rows[0][0], str):
            is_time = rows[0][0][:4].isdigit() and rows[0][0][4:5] == "-"
            chart = {"type": "line" if is_time else "bar", "x": [r[0] for r in rows],
                     "series": [{"name": columns[i], "data": [r[i] for r in rows]} for i in numeric[:4]]}
    caveats = ["Result truncated to 500 rows."] if out["truncated"] else []
    return result(title, findings, columns, rows, f"SQL: {sql}", caveats, chart)
