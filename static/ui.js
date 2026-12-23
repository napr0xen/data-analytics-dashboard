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

// Lucide-style line icons, one size and stroke.
const ICONS = {
  trash: "M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6",
  upload: "M12 16V4M7 9l5-5 5 5M4 20h16",
  check: "M4 12.5 9.5 18 20 6.5",
  arrow: "M5 12h14M13 6l6 6-6 6",
  alert: "M12 9v4M12 17h.01M10.3 4 2.6 18a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 4a2 2 0 0 0-3.4 0",
};

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: 16, height: 16, fill: "none", stroke: "currentColor",
    "stroke-width": 1.75, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) svg.setAttribute(k, v);
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

export const note = (text) => el("p", { class: "note" }, icon("alert"), el("span", {}, text));
export const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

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

const isNumber = (v) => typeof v === "number";

export function table(columns, rows) {
  const numeric = columns.map((_, i) => rows.some((r) => isNumber(r[i])) && rows.every((r) => r[i] == null || isNumber(r[i])));
  const cell = (v, i) => el("td", { class: numeric[i] && "num" },
    v == null ? "—" : isNumber(v) ? numberFormat.format(v) : String(v).replace(/T00:00:00(\.0+)?$/, ""));
  return el("div", { class: "table-wrap", tabindex: "0" },
    el("table", {},
      el("thead", {}, el("tr", {}, columns.map((c, i) => el("th", { scope: "col", class: numeric[i] && "num" }, c)))),
      el("tbody", {}, rows.map((row) => el("tr", {}, row.map(cell))))));
}

const charts = new Set();
window.addEventListener("resize", () => charts.forEach((c) => c.resize()));

export function drawChart(node, spec) {
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  const chart = window.echarts.init(node);
  chart.setOption(chartOption(spec, dark));
  charts.add(chart);
}

// Frees charts whose element has been replaced.
export function disposeDetached() {
  charts.forEach((c) => { if (!c.getDom().isConnected) { c.dispose(); charts.delete(c); } });
}

export function disposeCharts() {
  charts.forEach((c) => c.dispose());
  charts.clear();
}

export function resultCard(result) {
  const plot = result.chart && el("div", { class: "chart", role: "img", "aria-label": `${result.title}. The same data is in the table below.` });
  const card = el("article", { class: "card" },
    el("h3", {}, result.title),
    el("ul", { class: "findings" }, result.findings.map((f) => el("li", {}, f))),
    result.caveats.map(note),
    plot,
    el("details", { open: !result.chart }, el("summary", {}, `Data, ${plural(result.table.rows.length, "row")}`),
      table(result.table.columns, result.table.rows)),
    el("details", {}, el("summary", {}, "How this was computed"),
      el("p", { class: "muted" }, result.method),
      el("p", { class: "stamp" }, `analysis ${result.id} · ${result.tool} ${JSON.stringify(result.params)}`)));
  // Charts need a laid-out size, so draw once the card is in the document.
  if (plot) requestAnimationFrame(() => plot.isConnected && drawChart(plot, result.chart));
  return card;
}
