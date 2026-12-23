import numpy as np
import pandas as pd
import pytest

from datalens.analytics import AnalysisError, time_series
from datalens.ingest import ingest
from datalens.tools import replay, run


def test_aggregate_matches_pandas(sales, sample_csv):
    truth = pd.read_csv(sample_csv).groupby("region").revenue.sum()
    out = run(sales, "aggregate", {"dataset": "sales", "value": "revenue", "by": "region"})
    assert {r[0]: r[1] for r in out["table"]["rows"]} == pytest.approx(truth.to_dict())


def test_grouping_is_never_silently_dropped(sales):
    out = run(sales, "aggregate", {"dataset": "sales", "value": "revenue", "by": "region", "time": "order_date"})
    assert out["table"]["columns"] == ["region", "revenue"]
    with pytest.raises(AnalysisError, match="not both"):
        run(sales, "aggregate", {"dataset": "sales", "by": "region", "grain": "month"})


def test_explains_injected_slump(sales):
    out = run(sales, "explain_change", {"dataset": "sales", "value": "revenue", "period": "2025-11"})
    drivers = " ".join(out["findings"])
    assert "Largest driver in region: East changed by -" in drivers


def test_finds_injected_spike(sales):
    out = run(sales, "anomalies", {"dataset": "sales", "value": "units"})
    assert out["table"]["rows"][0][0] == "2025-06-17"


def test_relationships(sales):
    text = " ".join(run(sales, "relationships", {"dataset": "sales"})["findings"])
    assert "revenue and cost rise together" in text


def test_forecast_is_backtested_and_bounded(sales):
    out = run(sales, "forecast", {"dataset": "sales", "value": "revenue", "grain": "month", "horizon": 3})
    for period, predicted, low, high in out["table"]["rows"]:
        assert low <= predicted <= high and period.startswith("2026")
    assert "backtest" in out["method"]
    weekly = run(sales, "forecast", {"dataset": "sales", "grain": "quarter", "horizon": 40, "value": "cost"})
    assert len(weekly["table"]["rows"]) == 2 and any("limited" in c for c in weekly["caveats"])


def test_forecast_refuses_thin_history(workspace, tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("d,v\n2025-01-01,1\n2025-02-01,2\n2025-03-01,3\n")
    ingest(workspace, path, "t.csv")
    with pytest.raises(AnalysisError, match="at least 8"):
        run(workspace, "forecast", {"dataset": "t"})


def test_partial_periods_are_excluded():
    frame = pd.DataFrame({"d": pd.date_range("2025-01-01", "2025-03-10"), "v": np.ones(69)})
    series, caveats = time_series(frame, "d", "v", "sum", "month")
    assert [str(i) for i in series.index] == ["2025-01", "2025-02"] and "incomplete" in caveats[0]


@pytest.mark.parametrize("name,params", [
    ("aggregate", {"dataset": "sales", "value": "nope"}),
    ("aggregate", {"dataset": "missing"}),
    ("aggregate", {"dataset": "sales", "agg": "evil"}),
    ("aggregate", {"dataset": "sales", "extra": 1}),
    ("aggregate", {"dataset": "sales", "filters": {"region": "Mars"}}),
    ("sql", {}),
    ("shell", {}),
])
def test_bad_parameters(sales, name, params):
    with pytest.raises(AnalysisError):
        run(sales, name, params)


@pytest.mark.parametrize("name,params", [
    ("overview", {"dataset": "sales"}),
    ("aggregate", {"dataset": "sales", "value": "revenue", "grain": "month"}),
    ("forecast", {"dataset": "sales", "value": "revenue"}),
    ("sql", {"sql": "select region, count(*) n from sales group by 1 order by 1"}),
])
def test_replay_reproduces(sales, name, params):
    out = run(sales, name, params)
    assert replay(sales, out["id"])["reproduced"]


def test_sql_replay_ignores_unrelated_datasets(sales, tmp_path):
    out = run(sales, "sql", {"sql": "select count(*) from sales"})
    other = tmp_path / "o.csv"
    other.write_text("a\n1\n")
    ingest(sales, other, "o.csv")
    sales.delete_dataset("o")
    assert list(sales.analysis(out["id"])["datasets"]) == ["sales"] and replay(sales, out["id"])["reproduced"]


def test_replay_detects_removed_data(sales):
    out = run(sales, "overview", {"dataset": "sales"})
    sales.delete_dataset("sales")
    assert not replay(sales, out["id"])["reproduced"]
