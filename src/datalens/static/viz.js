// Hand-drawn SVG visuals: the column profiler, the lens spinner and the empty-state figure.
import { el, plural } from "./ui.js";

export function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}

const short = (v) => (typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : String(v).replace(/T00:00:00(\.0+)?$/, ""));

// Marks are inspectable by pointer, touch and arrow keys; the readout names the one in focus.
function inspectable(marks, labels, resting, name) {
  const readout = el("span", { class: "readout" }, resting);
  const plot = svg("svg", { class: "dist", viewBox: "0 0 100 32", preserveAspectRatio: "none", tabindex: "0", role: "group",
    "aria-label": `${name}: ${resting}. Use arrow keys to inspect.` }, ...marks);
  let at = -1;
  const pick = (i) => {
    marks[at]?.classList.remove("on");
    at = i;
    marks[at]?.classList.add("on");
    readout.textContent = labels[at] ?? resting;
  };
  plot.addEventListener("pointermove", (e) => {
    const box = plot.getBoundingClientRect();
    const x = ((e.clientX - box.left) / box.width) * 100;
    pick(marks.findIndex((m) => x < Number(m.dataset.end)));
  });
  plot.addEventListener("pointerleave", () => pick(-1));
  plot.addEventListener("blur", () => pick(-1));
  plot.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    pick(Math.max(0, Math.min(marks.length - 1, at + step)));
  });
  return el("div", { class: "plot" }, plot, readout);
}

function mark(x, width, y, height, i) {
  const rect = svg("rect", { x, y, width: Math.max(width - 0.6, 0.4), height, rx: 0.5 });
  rect.dataset.end = x + width;
  rect.style.setProperty("--i", i);
  return rect;
}

function histogram(c) {
  const { counts, edges } = c.histogram;
  const peak = Math.max(...counts, 1);
  const width = 100 / counts.length;
  const marks = counts.map((n, i) => {
    const height = n ? Math.max((n / peak) * 30, 1) : 0;
    return mark(i * width, width, 32 - height, height, i);
  });
  return inspectable(marks, counts.map((n, i) => `${short(edges[i])} to ${short(edges[i + 1])}: ${plural(n, "row")}`),
    `${short(c.min)} to ${short(c.max)}, median ${short(c.median)}`, c.name);
}

function shares(c, rows) {
  const rest = rows - c.missing - c.top.reduce((n, t) => n + t.count, 0);
  const parts = [...c.top.map((t) => [short(t.value), t.count]), ...(rest > 0 ? [["all other values", rest]] : [])];
  const total = parts.reduce((n, [, count]) => n + count, 0) || 1;
  let x = 0;
  const marks = parts.map(([, count], i) => {
    const width = (count / total) * 100;
    const rect = mark(x, width, 10, 22, i);
    x += width;
    return rect;
  });
  return inspectable(marks, parts.map(([v, n]) => `${v}: ${plural(n, "row")} (${((n / total) * 100).toFixed(1)}%)`),
    `${plural(c.distinct, "value")}, most common ${parts[0]?.[0] ?? "none"}`, c.name);
}

export function profiler(p) {
  return el("ul", { class: "columns" }, p.columns.map((c) => el("li", {},
    el("div", { class: "who" }, el("strong", {}, c.name),
      el("span", { class: "muted" }, `${c.role}, ${c.type}, ${c.distinct.toLocaleString()} distinct${c.missing ? `, ${c.missing.toLocaleString()} missing` : ""}`)),
    c.histogram ? histogram(c) : c.top?.length ? shares(c, p.rows)
      : el("p", { class: "plot readout" }, c.min != null ? `${short(c.min)} to ${short(c.max)}, ${plural(c.distinct, "value")}` : plural(c.distinct, "value")))));
}

export const lens = () => svg("svg", { class: "lens", viewBox: "0 0 24 24", width: 20, height: 20, "aria-hidden": "true" },
  svg("circle", { cx: 12, cy: 12, r: 9 }), svg("circle", { class: "sweep", cx: 12, cy: 12, r: 9 }), svg("path", { d: "M8.5 15v-3M12 15V8.5M15.5 15v-5" }));

// A sheet of rows with a lens that sweeps over it once, and again on hover.
export function emptyFigure() {
  const rows = [28, 44, 60, 76].flatMap((y) => [[34, 30], [72, 46], [126, 40]].map(([x, w]) => svg("rect", { class: "cell", x, y, width: w, height: 7, rx: 3 })));
  return svg("svg", { class: "figure", viewBox: "0 0 200 112", width: 260, height: 146, "aria-hidden": "true" },
    svg("rect", { class: "sheet", x: 22, y: 12, width: 156, height: 84, rx: 8 }), ...rows,
    svg("g", { class: "glass" }, svg("circle", { cx: 118, cy: 58, r: 24 }), svg("path", { d: "M136 76l18 18" }),
      svg("path", { class: "bars", d: "M108 68v-9M118 68V47M128 68V55" })));
}
