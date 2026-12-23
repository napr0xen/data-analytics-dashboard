# DataLens

An AI data analyst that does not do arithmetic in its head. Upload a spreadsheet or export, ask a
question in plain English, and get an answer whose numbers come from recorded computations that you can
inspect, re-run and put in a report.

## Demo

**[▶ Try the live demo](https://datalens-demo-occb.onrender.com/)**. When it asks for an access token, enter `datalens-public-demo` (it may ask twice).

> **Do not upload anything private.** This is one shared public workspace: every visitor can see and delete everyone's files, questions and analyses. It runs the offline analyst on free hosting, so the first visit after a quiet spell can take a minute, and uploads and history are lost at each restart. Hosted on Render from `main` using [`render.yaml`](render.yaml).

![Tour of DataLens: dataset overview, a plain-English question, analysis form, history](docs/demo/tour.gif)

Captured with the synthetic sample data (`examples/make_sample.py`) and the offline analyst, so no language model was involved. Full-size screenshots: [overview](docs/demo/overview.png) · [ask](docs/demo/ask.png) · [analyze](docs/demo/analyze.png) · [history](docs/demo/history.png)

To run it, follow [Quick start](#quick-start).

## Quick start

Needs [uv](https://docs.astral.sh/uv/) (it fetches Python).

```bash
uv sync
```

```bash
uv run python examples/make_sample.py
```

```bash
uv run datalens load examples/sales.csv
```

```bash
uv run datalens
```

Open <http://127.0.0.1:8000> and try "Why did revenue drop in November 2025?".

### Choosing the analyst

| Setup | What you get | What leaves your machine |
|---|---|---|
| `ANTHROPIC_API_KEY` in `.env` | Claude picks the analyses and writes the answer | Question, schema, computed results (which include data values) |
| [Ollama](https://ollama.com) with `ollama pull qwen3:4b` | Same, with a local model | Nothing |
| Neither | Keyword-based offline analyst: same computations, plain findings | Nothing |

All settings are listed in [.env.example](.env.example). If a model call fails, the offline analyst answers
and the reply says so.

### Docker

```bash
docker build -t datalens .
```

The container needs a token. Create one, note it (the browser asks for it), then start:

```bash
export DATALENS_TOKEN="$(openssl rand -hex 16)" && echo "$DATALENS_TOKEN"
```

```bash
docker run --rm -p 127.0.0.1:8000:8000 -e DATALENS_TOKEN -v datalens-data:/data datalens
```

## What it does

- **Imports** CSV/TSV, Excel (every sheet), JSON/JSONL, Parquet and SQLite files. Text that is really
  numbers or dates is converted, and each conversion is reported.
- **Profiles** every dataset: column roles, distributions, missing values, duplicates, extreme values and
  suggested questions.
- **Analyses**: totals, rankings and trends (with a trend test); why a measure changed, by segment;
  correlations and group differences with multiple-testing correction; anomalies against a rolling
  baseline; forecasts chosen by backtest, with a range; read-only SQL, including joins across datasets.
- **Explains**: every result carries findings, caveats, method and the data behind its chart.
- **Reproduces**: each run records its tool, parameters, data hashes and result hash. "Re-run and verify"
  checks them.
- **Reports**: self-contained HTML (print to PDF from the browser) or Markdown, with each analysis
  re-verified as the report is built.

## Architecture

```
file -> ingest -> immutable Parquet + SQLite metadata
                        |
          query (locked DuckDB)   analytics (pandas / SciPy / statsmodels)
                        \              /
                     tools + analysis ledger  <- the only source of numbers
                        |            |
            agent (Claude | Ollama | offline)     reports
                        \            /
                     FastAPI -> ES modules + ECharts
```

| Module | Responsibility |
|---|---|
| `ingest.py`, `store.py` | Parsing, typing, limits, persistence |
| `query.py` | Sandboxed SQL |
| `profile.py`, `analytics.py` | Data understanding and statistics |
| `tools.py` | Tool schemas, validation, ledger, replay |
| `agent.py`, `llm.py`, `planner.py`, `grounding.py` | Question answering and number checking |
| `api.py`, `static/`, `report.py` | Web app and reports |

## Decisions

Researched in December 2026. Product landscape: tools such as Power BI Copilot, ThoughtSpot, Hex and Julius
lean on a modelled semantic layer or on showing generated code so an analyst can audit it. Sources found
were mostly vendor-written, with no independent accuracy benchmark, so they are treated as directional.
Published text-to-SQL results vary widely with how much schema context is supplied
([dbt's vendor benchmark](https://docs.getdbt.com/blog/semantic-layer-vs-text-to-sql-2026),
[a Spider 2.0 semantic-layer study](https://arxiv.org/pdf/2606.31041)).

| Problem | Options compared | Chosen, and the trade-off |
|---|---|---|
| Models produce plausible wrong numbers | Free-form generated Python; text-to-SQL only; semantic layer; **typed tools plus SQL fallback** | Typed tools. Each is tested, validated and replayable, and no model-written code runs. Less flexible than a code interpreter. A semantic layer needs modelling work that someone uploading a CSV will not do. |
| Analytical storage | pandas in memory; SQLite; PostgreSQL; **DuckDB + Parquet** | Columnar, embedded, no server, and immutable files make hashing trivial. Single node only. |
| Running untrusted SQL | Keyword blocklist; **allow-list on DuckDB's parse tree, data copied into memory, external access off, config locked**; container per query | A blocklist was tried and could be bypassed by quoting a name. A container per query is stronger but too heavy for a single-user tool. Each query pays to load its tables. |
| Agent framework | LangChain or similar; **plain loop over the provider API** | About 60 lines, no hidden prompts. New providers are written by hand. |
| Trusting the written answer | Trust the model; second model as judge; **deterministic number check** | Cheap and predictable. It cannot tell whether a real number is used in the wrong sense. |
| Forecasting | One fixed model; AutoML; a foundation forecasting model; **small set compared by rolling backtest** | Honest about weak forecasts ("did not beat last value"). No external regressors. |
| Anomalies | Isolation forest; **robust z-score around a rolling, weekday-aware baseline** | Explainable in one sentence. Misses purely multivariate anomalies, so scikit-learn was dropped. |
| Web layer | Streamlit; Flask; React/Next SPA; **FastAPI + no-build ES modules** | One process, no Node toolchain. A much larger UI would justify a framework. |
| Charts | Server-drawn images; Plotly; **ECharts, vendored** (Apache-2.0) | Works offline and inside exported reports. Adds about 1 MB to each report. |
| Users and auth | Accounts and roles; **single user, loopback by default, shared token to expose** | No multi-tenant claims to get wrong. |

## Security

- Listens on `127.0.0.1` only unless `DATALENS_TOKEN` is set. Host header allow-list against DNS rebinding,
  a required custom header against cross-site requests, a strict Content-Security-Policy, and the UI never
  inserts data as HTML.
- Limits: 200 MB per file, 5 million cells per dataset, 500 columns, bounded query time, memory and result
  size.
- SQL is restricted as described above. **DuckDB's settings and this allow-list are defence in depth, not an
  OS sandbox.** Parsers also run in the server process. Do not expose this to untrusted users without
  putting it in a container or VM with resource limits.
- Data values and file contents can contain text aimed at a model. The model can only call read-only
  analyses, so the worst case is a misleading answer.
- A remote provider receives data values in tool results. Use Ollama or offline mode for data that must
  stay local. Data at rest is not encrypted.

## Limitations

- The number check flags figures it cannot trace. It does not prove the sentence around a figure is right,
  so read the findings under each answer.
- The offline analyst matches keywords and only handles common question shapes.
- Small local models sometimes pick a poor analysis. Claude support is covered by tests with a stand-in
  client; it has not been run against the live API.
- No live database connectors (upload a SQLite file or an export), scheduled refresh, multi-user accounts
  or in-place data editing.
- SQL that DuckDB cannot serialise (for example the `PIVOT` statement) is refused.
- Daily data with gaps (business days only, say) may have its latest period treated as incomplete.

## Development

```bash
uv run pytest -q
```

```bash
uv run ruff check .
```

Built in six milestones; each has a `milestone-N-*` branch merged into `main`.
