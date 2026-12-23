// DOM helpers, API client and result rendering. Data reaches the page only through text nodes.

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

// Categorical slots in fixed order (validated for colour-vision deficiency).
const PALETTE = {
  light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"],
  dark: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"],
};
const charts = new Set();
window.addEventListener("resize", () => charts.forEach((c) => c.resize()));

export function chartOption(spec, dark) {
  const colors = PALETTE[dark ? "dark" : "light"];
  const ink = dark ? "#a3a3a3" : "#5f5e5a";
  const grid = dark ? "#2c2c2c" : "#e8e7e2";
  const base = { color: colors, textStyle: { color: ink }, animation: false,
    tooltip: { renderMode: "richText", trigger: spec.type === "line" || spec.type === "bar" ? "axis" : "item" } };
  const axis = (extra) => ({ axisLabel: { color: ink, hideOverlap: true }, splitLine: { lineStyle: { color: grid } }, ...extra });
  if (spec.type === "heatmap") {
    return { ...base, grid: { left: 90, right: 20, top: 10, bottom: 90 },
      xAxis: axis({ type: "category", data: spec.x, axisLabel: { color: ink, rotate: 30 } }),
      yAxis: axis({ type: "category", data: spec.y }),
      visualMap: { min: -1, max: 1, calculable: false, orient: "horizontal", left: "center", bottom: 0, textStyle: { color: ink },
        inRange: { color: dark ? ["#eb6263", "#383838", "#338ced"] : ["#ec4647", "#efefef", "#257de0"] } },
      series: [{ type: "heatmap", data: spec.series[0].data, label: { show: spec.x.length <= 8 } }] };
  }
  const forecast = spec.series.some((s) => s.name === "forecast");
  const series = spec.series.map((s, i) => ({
    name: s.name, type: spec.type, data: s.data, connectNulls: false,
    ...(spec.type === "line" && { showSymbol: false, lineStyle: { width: 2, type: s.style || "solid" },
      ...(forecast && i > 0 && { color: colors[1] }) }),
    ...(spec.type === "bar" && { itemStyle: { borderRadius: [4, 4, 0, 0] }, barMaxWidth: 40 }),
  }));
  if (spec.points?.length) {
    series.push({ name: "unusual", type: "scatter", symbolSize: 10, color: colors[4], data: spec.points });
  }
  return { ...base, grid: { left: 10, right: 16, top: series.length > 1 ? 36 : 12, bottom: 8, containLabel: true },
    legend: series.length > 1 ? { textStyle: { color: ink }, top: 0 } : undefined,
    xAxis: axis({ type: "category", data: spec.x, boundaryGap: spec.type === "bar",
      // Every bar needs its name, so rotate instead of hiding labels when there are only a few.
      ...(spec.type === "bar" && spec.x.length <= 12 && { axisLabel: { color: ink, interval: 0, rotate: spec.x.length > 5 ? 30 : 0 } }) }),
    yAxis: axis({ type: "value", scale: spec.type === "line" }), series };
}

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
