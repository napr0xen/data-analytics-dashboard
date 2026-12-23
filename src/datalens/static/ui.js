// DOM helpers, API client and result rendering. Data reaches the page only through text nodes.
import { chartOption } from "./charts.js";

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value === true) node.setAttribute(key, "");
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}

let token = sessionStorage.getItem("datalens-token") || "";

export async function api(path, options = {}) {
  const headers = { "X-DataLens": "1", ...(token && { Authorization: `Bearer ${token}` }) };
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    options = { ...options, body: JSON.stringify(options.json) };
  }
  const response = await fetch(`/api${path}`, { ...options, headers });
  if (response.status === 401) {
    token = window.prompt("Access token") || "";
    if (token) {
      sessionStorage.setItem("datalens-token", token);
      return api(path, options);
    }
  }
  if (options.blob && response.ok) return response.blob();
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || body.detail?.[0]?.msg || `Request failed (${response.status})`);
  return body;
}

export function notify(message) {
  const notice = document.getElementById("notice");
  notice.textContent = message || "";
  notice.hidden = !message;
}

export async function busy(button, task) {
  button.disabled = true;
  notify("");
  try {
    await task();
  } catch (error) {
    notify(error.message);
  } finally {
    button.disabled = false;
  }
}

const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 });

export function table(columns, rows) {
  return el("div", { class: "table-wrap", tabindex: "0" },
    el("table", {},
      el("thead", {}, el("tr", {}, columns.map((c) => el("th", { scope: "col" }, c)))),
      el("tbody", {}, rows.map((row) => el("tr", {}, row.map((v) =>
        typeof v === "number" ? el("td", { class: "num" }, numberFormat.format(v)) : el("td", {}, v == null ? "—" : String(v))
      ))))));
}

const charts = new Set();
window.addEventListener("resize", () => charts.forEach((c) => c.resize()));

export function drawChart(node, spec) {
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  const chart = window.echarts.init(node);
  chart.setOption(chartOption(spec, dark));
  charts.add(chart);
}

export function disposeCharts() {
  charts.forEach((c) => c.dispose());
  charts.clear();
}

export function resultCard(result, extra) {
  const plot = result.chart && el("div", { class: "chart", role: "img", "aria-label": `${result.title}. Data is in the table below.` });
  const card = el("article", { class: "card" },
    el("h3", {}, result.title),
    el("ul", {}, result.findings.map((f) => el("li", {}, f))),
    result.caveats.map((c) => el("p", { class: "caveat" }, c)),
    plot,
    el("details", { open: !result.chart }, el("summary", {}, `Data (${result.table.rows.length} rows)`), table(result.table.columns, result.table.rows)),
    el("details", {}, el("summary", {}, "How this was computed"),
      el("p", { class: "muted" }, result.method),
      el("p", { class: "muted" }, `Analysis ${result.id}: ${result.tool} ${JSON.stringify(result.params)}`)),
    extra);
  // Charts need a laid-out size, so draw once the card is in the document.
  if (plot) requestAnimationFrame(() => plot.isConnected && drawChart(plot, result.chart));
  return card;
}
