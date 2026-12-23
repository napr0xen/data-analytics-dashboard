import pytest

from datalens.ingest import ingest
from datalens.report import build_report
from datalens.store import NotFound
from datalens.tools import run


def test_report_is_self_contained_and_verified(sales):
    a = run(sales, "aggregate", {"dataset": "sales", "value": "revenue", "by": "region"})
    page = build_report(sales, "Q4", [a["id"]])
    assert "Verified: re-running gave the identical result." in page and "echarts" in page
    assert "<script src" not in page
    md = build_report(sales, "Q4", [a["id"]], "md")
    assert "| region | revenue |" in md


def test_report_escapes_hostile_data(workspace, tmp_path):
    path = tmp_path / "x.csv"
    path.write_text('name,v\n"</script><script>alert(1)</script>",1\nok,2\n')
    ingest(workspace, path, "x.csv")
    a = run(workspace, "aggregate", {"dataset": "x", "value": "v", "by": "name"})
    for fmt in ("html", "md"):
        assert "<script>alert(1)" not in build_report(workspace, "<b>t</b>", [a["id"]], fmt)


def test_report_flags_missing_data(sales):
    a = run(sales, "overview", {"dataset": "sales"})
    sales.delete_dataset("sales")
    assert "NOT VERIFIED" in build_report(sales, "r", [a["id"]])
    with pytest.raises(NotFound):
        build_report(sales, "r", ["nope"])
