import { api, busy, disposeCharts, disposeDetached, drawChart, el, icon, note, notify, plural, resultCard, table } from "./ui.js";

const state = { datasets: [], current: null, view: "overview", tools: {}, profiles: {} };
const view = document.getElementById("view");

async function profileOf(name) {
  state.profiles[name] ||= await api(`/datasets/${encodeURIComponent(name)}/profile`);
  return state.profiles[name];
}

async function refresh(select) {
  state.datasets = await api("/datasets");
  state.profiles = {};
  const names = state.datasets.map((d) => d.name);
  state.current = select || (names.includes(state.current) ? state.current : names[0]) || null;
  renderSidebar();
  await show(state.view);
}

function renderSidebar() {
  document.getElementById("datasets").replaceChildren(...state.datasets.map((d) =>
    el("li", { class: d.name === state.current && "current" },
      el("button", { class: "pick", "aria-current": String(d.name === state.current), onclick: () => { state.current = d.name; renderSidebar(); show(state.view); } },
        d.name, el("div", { class: "muted" }, plural(d.rows, "row"))),
      el("button", { class: "remove", "aria-label": `Delete ${d.name}`, title: `Delete ${d.name}`, onclick: (e) => {
        if (window.confirm(`Delete dataset "${d.name}"? This cannot be undone.`)) {
          busy(e.currentTarget, async () => { await api(`/datasets/${encodeURIComponent(d.name)}`, { method: "DELETE" }); await refresh(); });
        }
      } }, icon("trash")))));
}

async function show(name) {
  state.view = name;
  notify("");
  disposeCharts();
  for (const b of document.querySelectorAll("nav button")) b.setAttribute("aria-current", String(b.dataset.view === name));
  if (!state.current && name !== "report") {
    view.replaceChildren(el("div", { class: "empty" }, el("h2", {}, "Add a file to start"),
      el("p", {}, "Upload a spreadsheet, export or SQLite database. You can then ask questions, and every number in an answer links to the calculation behind it."),
      el("button", { class: "primary", onclick: () => document.getElementById("file").click() }, "Choose a file")));
    return;
  }
  view.replaceChildren(el("p", { class: "muted" }, "Loading…"));
  try {
    const content = await VIEWS[name]();
    if (state.view === name) view.replaceChildren(...content);
  } catch (error) {
    view.replaceChildren();
    notify(error.message);
  }
}

// The overview's lead chart. A preview until saved, so browsing does not fill the history.
async function trendCard(p) {
  const url = `/datasets/${encodeURIComponent(p.name)}/trend`;
  let current = await api(url);
  if (!current.trend) return null;
  const card = el("article", { class: "card lead" });
  const measures = p.columns.filter((c) => c.role === "measure").map((c) => c.name);
  const select = el("select", { "aria-label": "Measure shown in the chart" },
    measures.map((m) => el("option", { value: m, selected: m === current.value }, m)));
  const draw = () => {
    const { trend } = current;
    const plot = el("div", { class: "chart", role: "img", "aria-label": `${trend.title}. ${trend.findings.join(" ")}` });
    const saved = el("span", { class: "muted", role: "status" });
    card.replaceChildren(
      el("div", { class: "row between" }, el("h3", {}, trend.title), measures.length > 1 ? select : ""),
      el("ul", { class: "findings" }, trend.findings.map((f) => el("li", {}, f))),
      plot,
      ...trend.caveats.map(note),
      el("div", { class: "row save" }, el("button", { onclick: (e) => busy(e.currentTarget, async () => {
        await api("/tools/aggregate", { method: "POST", json: { dataset: p.name, value: current.value, time: current.time } });
        saved.textContent = "Saved. Find it in History";
      }) }, "Save to history"), saved));
    requestAnimationFrame(() => plot.isConnected && drawChart(plot, trend.chart));
  };
  select.addEventListener("change", () => busy(select, async () => {
    current = await api(`${url}?value=${encodeURIComponent(select.value)}`);
    draw();
    disposeDetached();
  }));
  draw();
  return card;
}

async function overviewView() {
  const p = await profileOf(state.current);
  const trend = await trendCard(p);
  const missing = p.columns.reduce((n, c) => n + c.missing, 0);
  const histograms = p.columns.filter((c) => c.histogram).slice(0, 6).map((c) => {
    const plot = el("div", { class: "chart small", role: "img", "aria-label": `Distribution of ${c.name}: minimum ${c.min}, median ${c.median}, maximum ${c.max}` });
    requestAnimationFrame(() => plot.isConnected && drawChart(plot, { type: "bar",
      x: c.histogram.counts.map((_, i) => Number(c.histogram.edges[i].toPrecision(3))),
      series: [{ name: "rows", data: c.histogram.counts }] }));
    return el("div", { class: "card" }, el("h3", {}, c.name), plot);
  });
  return [
    el("h2", {}, p.title),
    el("p", { class: "lede" }, [plural(p.rows, "row"), plural(p.columns.length, "column"),
      plural(missing, "missing value"), plural(p.duplicates, "duplicate row")].join(" · ")),
    trend,
    el("div", { class: "card" }, el("h3", {}, "Questions to start with"), el("div", { class: "chips" },
      p.suggestions.map((s) => el("button", { onclick: async () => { await show("ask"); submitQuestion(s); } }, s)))),
    p.warnings.length ? el("div", { class: "card" }, el("h3", {}, "Data quality"), p.warnings.map(note)) : null,
    el("div", { class: "card" }, el("h3", {}, "Columns"),
      table(["column", "type", "role", "missing", "distinct", "min", "max"],
        p.columns.map((c) => [c.name, c.type, c.role, c.missing, c.distinct, c.min, c.max]))),
    histograms.length ? el("div", { class: "grid" }, histograms) : null,
    el("div", { class: "card" }, el("h3", {}, "First rows"), table(p.preview.columns, p.preview.rows)),
  ].filter(Boolean);
}

function prose(text) {
  return text.split("\n").filter((l) => l.trim()).map((line) => {
    // Bold is rendered; other markdown marks are removed rather than shown literally.
    const clean = line.replace(/^#+\s*/, "").replace(/^\s*[-*]\s+/, "• ").replace(/(?<![*\w])\*(?!\*)([^*]+)\*(?![*\w])/g, "$1").replace(/`([^`]*)`/g, "$1");
    const parts = clean.split(/\*\*(.+?)\*\*/);
    return el("p", {}, parts.map((part, i) => (i % 2 ? el("strong", {}, part) : part)));
  });
}

function replyBlock(content, meta, analyses) {
  return el("div", {},
    el("div", { class: "card answer" }, prose(content),
      meta.notice ? note(meta.notice) : null,
      meta.unverified?.length ? note(`Check these figures: ${meta.unverified.join(", ")} could not be traced to a computed result.`) : null,
      el("p", { class: "stamp" }, meta.provider === "offline" ? "offline analyst, no language model" : `written by ${meta.model} (${meta.provider})`)),
    analyses.map((a) => resultCard(a)));
}

let log;
async function submitQuestion(question) {
  const button = document.querySelector("form.ask button");
  await busy(button, async () => {
    const pending = el("p", { class: "muted" }, "Analysing…");
    const started = Date.now();
    const clock = setInterval(() => { pending.textContent = `Analysing… ${Math.round((Date.now() - started) / 1000)}s`; }, 1000);
    log.append(el("p", { class: "question" }, question), pending);
    pending.scrollIntoView({ block: "nearest" });
    try {
      // Naming the selected dataset keeps the answer on what the user is looking at.
      const mentions = state.datasets.some((d) => question.toLowerCase().includes(d.name.replaceAll("_", " ")));
      const reply = await api("/ask", { method: "POST", json: { question: mentions || state.datasets.length < 2 ? question : `${question} (dataset: ${state.current})` } });
      pending.replaceWith(replyBlock(reply.answer, reply, reply.analyses));
    } catch (error) {
      pending.remove();
      throw error;
    } finally {
      clearInterval(clock);
    }
  });
}

async function askView() {
  const [messages, p] = await Promise.all([api("/messages"), profileOf(state.current)]);
  log = el("div", {});
  for (const m of messages.slice(-12)) {
    if (m.role === "user") log.append(el("p", { class: "question" }, m.content));
    else {
      const analyses = await Promise.all((m.meta.analyses || []).map((id) => api(`/analyses/${id}`)));
      log.append(replyBlock(m.content, m.meta, analyses.map((a) => ({ ...a.result, id: a.id, tool: a.tool, params: a.params }))));
    }
  }
  const input = el("input", { type: "text", required: true, maxlength: 4000, "aria-label": "Your question", placeholder: "Ask about your data…" });
  const clear = el("button", { onclick: (e) => busy(e.currentTarget, async () => { await api("/messages", { method: "DELETE" }); await show("ask"); }) }, "Clear conversation");
  return [
    el("h2", {}, `Ask about ${state.current}`),
    el("div", { class: "chips" }, p.suggestions.map((s) => el("button", { onclick: () => submitQuestion(s) }, s))),
    log,
    messages.length ? clear : "",
    el("div", { class: "composer" },
      el("form", { class: "ask", onsubmit: (e) => { e.preventDefault(); const q = input.value.trim(); input.value = ""; if (q) submitQuestion(q); } },
        input, el("button", { class: "primary", type: "submit" }, "Ask"))),
  ];
}

const LABELS = { overview: "Data overview", aggregate: "Totals and trends", explain_change: "Explain a change",
  relationships: "Relationships", anomalies: "Anomalies", forecast: "Forecast", sql: "SQL query" };

// The tool descriptions are written for the model; this one names parameters a person never sees.
const HINTS = { aggregate: "Totals, averages or counts, ranked by group or traced over time with a trend test." };
const FIELDS = { value: "Measure", agg: "Calculation", by: "Group by", time: "Date column", grain: "Period",
  top: "Groups to show", filters: "Filter (column=value)", period: "Period to explain", horizon: "Periods ahead",
  sensitivity: "Outlier threshold" };
const CHOICES = { sum: "Total", avg: "Average", count: "Row count", min: "Minimum", max: "Maximum", median: "Median",
  day: "Day", week: "Week", month: "Month", quarter: "Quarter", year: "Year" };

function field(key, spec, p, required) {
  const columns = p.columns.map((c) => c.name);
  const choices = spec.enum
    || (key === "value" && p.columns.filter((c) => ["number", "integer"].includes(c.type)).map((c) => c.name))
    || (key === "time" && p.columns.filter((c) => c.type === "datetime").map((c) => c.name))
    || (key === "by" && columns);
  if (key === "sql") {
    const box = el("textarea", { name: key, required: true, "aria-label": "SQL", spellcheck: "false" });
    box.value = `SELECT * FROM "${p.name}" LIMIT 20`;
    return box;
  }
  const control = choices
    ? el("select", { name: key }, el("option", { value: "" }, "Auto"), choices.map((c) => el("option", { value: c }, (spec.enum && CHOICES[c]) || c)))
    : el("input", { name: key, type: ["integer", "number"].includes(spec.type) ? "number" : "text", step: spec.type === "integer" ? 1 : "any", required });
  return el("label", { title: spec.description }, FIELDS[key] || key, control);
}

async function analyzeView() {
  const p = await profileOf(state.current);
  const output = el("div", {});
  const form = el("form", { class: "card" });
  const picker = el("select", { "aria-label": "Analysis type" },
    Object.keys(state.tools).map((n) => el("option", { value: n }, LABELS[n] || n)));
  const build = () => {
    const tool = state.tools[picker.value];
    const fields = Object.entries(tool.schema.properties)
      .filter(([key]) => key !== "dataset" && key !== "title")
      .map(([key, spec]) => field(key, spec, p, false));
    form.replaceChildren(el("p", { class: "muted" }, HINTS[picker.value] || tool.description), el("div", { class: "fields" }, fields),
      el("button", { class: "primary", type: "submit" }, "Run analysis"));
  };
  picker.addEventListener("change", build);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const tool = picker.value;
    const params = tool === "sql" ? {} : { dataset: state.current };
    for (const [key, raw] of new FormData(form)) {
      const value = String(raw).trim();
      if (!value) continue;
      if (key === "filters") {
        const [column, ...rest] = value.split("=");
        params.filters = { [column.trim()]: rest.join("=").trim() };
      } else params[key] = value;
    }
    busy(e.submitter, async () => output.prepend(resultCard(await api(`/tools/${tool}`, { method: "POST", json: params }))));
  });
  picker.value = "aggregate";
  build();
  return [el("h2", {}, `Analyze ${state.current}`), el("p", {}, picker), form, output];
}

async function reportView() {
  const analyses = await api("/analyses");
  if (!analyses.length) {
    return [el("div", { class: "empty" }, el("h2", {}, "No analyses yet"),
      el("p", {}, "Every analysis you run or ask for is kept here, ready to re-check or put in a report."))];
  }
  const items = analyses.map((a) => {
    const status = el("span", { class: "muted", role: "status" });
    return el("li", {},
      el("label", {}, el("input", { type: "checkbox", value: a.id }), el("span", {}, el("strong", {}, a.result.title),
        el("span", { class: "muted" }, `${new Date(a.created * 1000).toLocaleString()} · ${a.result.findings[0]}`))),
      el("button", { onclick: (e) => busy(e.currentTarget, async () => {
        const out = await api(`/analyses/${a.id}/replay`, { method: "POST" });
        status.textContent = `${out.reproduced ? "Reproduced" : "Not reproduced"}: ${out.reason}`;
      }) }, "Re-run and verify"), status);
  });
  return [el("h2", {}, "History and reports"), el("p", { class: "lede" }, "Tick the analyses to include, then download a report"),
    ...reportControls(), el("ul", { class: "history" }, items)];
}

function reportControls() {
  const title = el("input", { type: "text", value: "Analysis report", maxlength: 200, "aria-label": "Report title" });
  const boxes = () => [...view.querySelectorAll(".history input")];
  const ticked = () => boxes().filter((c) => c.checked);
  const make = (format) => (e) => busy(e.currentTarget, async () => {
    const ids = ticked().map((c) => c.value).reverse();
    const blob = await api("/report", { method: "POST", json: { title: title.value || "Analysis report", analysis_ids: ids, format }, blob: true });
    const link = el("a", { href: URL.createObjectURL(blob), download: `report.${format}` });
    link.click();
    URL.revokeObjectURL(link.href);
  });
  const html = el("button", { class: "primary", disabled: true, onclick: make("html") }, "Download HTML report");
  const md = el("button", { disabled: true, onclick: make("md") }, "Download Markdown");
  const count = el("span", { class: "muted", role: "status" }, "None selected");
  const update = () => {
    const n = ticked().length;
    html.disabled = md.disabled = n === 0 || n > 50;
    count.textContent = n > 50 ? "A report holds up to 50 analyses" : n ? `${n} selected` : "None selected";
    all.textContent = n ? "Clear selection" : "Select all";
  };
  const all = el("button", { onclick: () => {
    const on = ticked().length === 0;
    boxes().forEach((c, i) => { c.checked = on && i < 50; });
    update();
  } }, "Select all");
  // The list renders beside these controls, so listen on the view.
  view.onchange = (e) => { if (e.target.closest(".history")) update(); };
  return [el("div", { class: "card row" }, title, html, md, all, count)];
}

const VIEWS = { overview: overviewView, ask: askView, analyze: analyzeView, report: reportView };

document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
const picker = document.getElementById("file");
document.querySelector(".upload").prepend(icon("upload"));
document.querySelector(".upload").setAttribute("tabindex", "0");
document.querySelector(".upload").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); picker.click(); } });
async function importFile(file) {
  const data = new FormData();
  data.append("file", file);
  const status = document.getElementById("status");
  const before = status.textContent;
  status.textContent = `Importing ${file.name}…`;
  try {
    const created = await api("/datasets", { method: "POST", body: data });
    state.view = "overview";
    await refresh(created[0].name);
  } catch (error) {
    notify(error.message);
  }
  status.textContent = before;
}

picker.addEventListener("change", async () => {
  if (picker.files[0]) await importFile(picker.files[0]);
  picker.value = "";
});
const dragsFiles = (e) => e.dataTransfer?.types.includes("Files");
window.addEventListener("dragover", (e) => { if (dragsFiles(e)) { e.preventDefault(); document.body.classList.add("dropping"); } });
window.addEventListener("dragleave", (e) => { if (!e.relatedTarget) document.body.classList.remove("dropping"); });
window.addEventListener("drop", (e) => {
  if (!dragsFiles(e)) return;
  e.preventDefault();
  document.body.classList.remove("dropping");
  if (e.dataTransfer.files[0]) importFile(e.dataTransfer.files[0]);
});

(async () => {
  try {
    const [status, tools] = await Promise.all([api("/status"), api("/tools")]);
    state.tools = tools;
    document.getElementById("status").textContent = status.provider === "offline"
      ? "Offline analyst, no language model" : `Model: ${status.model}`;
    await refresh();
  } catch (error) {
    notify(error.message);
  }
})();
