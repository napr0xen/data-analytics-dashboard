"""Self-contained reports built from the analysis ledger, re-verified at the time of writing."""

import datetime as dt
import html
import json
from pathlib import Path

from .store import NotFound, Workspace
from .tools import replay

STATIC = Path(__file__).with_name("static")
MAX_ROWS = 100


def _script_json(value) -> str:
    """JSON that cannot close its <script> element."""
    return json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _sections(workspace: Workspace, ids: list[str]) -> list[dict]:
    sections = []
    for analysis_id in ids:
        record = workspace.analysis(analysis_id)
        try:
            check = replay(workspace, analysis_id)
        except (ValueError, NotFound) as exc:
            check = {"reproduced": False, "reason": str(exc)}
        sections.append({**record, "check": check})
    return sections


def _cell(value) -> str:
    return "—" if value is None else f"{value:,}" if isinstance(value, (int, float)) else str(value)


def _status(check: dict) -> str:
    return ("Verified: re-running gave the identical result." if check["reproduced"]
            else f"NOT VERIFIED: {check['reason']}")


def build_report(workspace: Workspace, title: str, ids: list[str], fmt: str = "html") -> str:
    sections = _sections(workspace, ids)
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
    sources = {d["name"]: d for d in workspace.datasets()}
    used = sorted({n for s in sections for n in s["datasets"]})
    provenance = [f"{n}: {sources[n]['rows']:,} rows from {sources[n]['source']}, sha256 {sources[n]['sha256'][:16]}"
                  if n in sources else f"{n}: no longer in the workspace" for n in used]
    return (_markdown if fmt == "md" else _html)(title, now, provenance, sections)


def _markdown(title, now, provenance, sections) -> str:
    def esc(value):
        return _cell(value).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace("\n", " ")

    out = [f"# {esc(title)}", "", f"Generated {now}", "", "## Data", *[f"- {esc(p)}" for p in provenance]]
    for s in sections:
        r, table = s["result"], s["result"]["table"]
        out += ["", f"## {esc(r['title'])}", "", *[f"- {esc(f)}" for f in r["findings"]]]
        out += [f"> Caveat: {esc(c)}" for c in r["caveats"]]
        out += ["", "| " + " | ".join(map(esc, table["columns"])) + " |", "|" + " --- |" * len(table["columns"])]
        out += ["| " + " | ".join(map(esc, row)) + " |" for row in table["rows"][:MAX_ROWS]]
        if len(table["rows"]) > MAX_ROWS:
            out.append(f"\n{len(table['rows']) - MAX_ROWS} more rows omitted.")
        out += ["", f"Method: {esc(r['method'])}", "",
                f"Analysis `{s['id']}` ({s['tool']}), result hash `{s['result_hash'][:16]}`. {esc(_status(s['check']))}"]
    return "\n".join(out) + "\n"


def _html(title, now, provenance, sections) -> str:
    def esc(value):
        return html.escape(_cell(value) if not isinstance(value, str) else value)

    body, charts = [], []
    for s in sections:
        r, table = s["result"], s["result"]["table"]
        body.append(f"<section><h2>{esc(r['title'])}</h2><ul>")
        body += [f"<li>{esc(f)}</li>" for f in r["findings"]]
        body.append("</ul>")
        body += [f'<p class="caveat">{esc(c)}</p>' for c in r["caveats"]]
        if r["chart"]:
            body.append(f'<div class="chart" id="c{len(charts)}" role="img" aria-label="{esc(r["title"])}"></div>')
            charts.append(r["chart"])
        head = "".join(f"<th>{esc(c)}</th>" for c in table["columns"])
        rows = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>"
                       for row in table["rows"][:MAX_ROWS])
        more = len(table["rows"]) - MAX_ROWS
        body.append(f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>")
        if more > 0:
            body.append(f"<p>{more} more rows omitted.</p>")
        body.append(f'<p class="meta">Method: {esc(r["method"])}<br>Analysis {esc(s["id"])} ({esc(s["tool"])}), '
                    f'result hash {esc(s["result_hash"][:16])}. <strong>{esc(_status(s["check"]))}</strong></p></section>')

    scripts = ""
    if charts:
        library = (STATIC / "vendor" / "echarts.min.js").read_text()
        module = (STATIC / "charts.js").read_text().replace("export function", "function")
        scripts = (f"<script>{library}</script><script>{module}\n"
                   f"{_script_json(charts)}.forEach((spec, i) => echarts.init(document.getElementById('c' + i))"
                   ".setOption(chartOption(spec, false)));</script>")
    sources = "".join(f"<li>{esc(p)}</li>" for p in provenance)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:">
<title>{esc(title)}</title>
<style>body{{font:14px/1.5 system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#141414}}
.chart{{width:100%;height:320px}}.caveat{{background:#fff3d6;padding:.4rem .7rem}}.meta{{color:#5f5e5a;font-size:12px}}
.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid #ddd;padding:.25rem .5rem;text-align:left}}
section{{break-inside:avoid-page;margin-bottom:2rem}}</style></head>
<body><h1>{esc(title)}</h1><p class="meta">Generated {now}</p><h2>Data</h2><ul>{sources}</ul>
{''.join(body)}{scripts}</body></html>
"""
