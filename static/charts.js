// Categorical slots in fixed order (validated for colour-vision deficiency).
const PALETTE = {
  light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"],
  dark: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"],
};
export function chartOption(spec, dark) {
  const colors = PALETTE[dark ? "dark" : "light"];
  const ink = dark ? "#a3a3a3" : "#5f5e5a";
  const grid = dark ? "#2c2c2c" : "#e8e7e2";
  const base = { color: colors, textStyle: { color: ink }, // Lines draw in once, unless the reader asked for less motion.
    animation: !window.matchMedia("(prefers-reduced-motion: reduce)").matches, animationDuration: 600, animationEasing: "cubicOut",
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
  // A change breakdown reads as a ranked list: names on the left, falls and rises told apart.
  if (spec.type === "bar" && spec.series.length === 1 && spec.series[0].name.startsWith("change")) {
    const down = dark ? "#eb6263" : "#c2363a";
    return { ...base, grid: { left: 8, right: 16, top: 8, bottom: 8, containLabel: true },
      xAxis: axis({ type: "value" }),
      yAxis: axis({ type: "category", data: spec.x, inverse: true, axisTick: { show: false }, axisLabel: { color: ink, interval: 0 } }),
      series: [{ name: spec.series[0].name, type: "bar", barMaxWidth: 20,
        data: spec.series[0].data.map((v) => ({ value: v, itemStyle: { color: v < 0 ? down : colors[0], borderRadius: 2 } })) }] };
  }
  const forecast = spec.series.some((s) => s.name === "forecast");
  const series = spec.series.map((s, i) => ({
    name: s.name, type: spec.type, data: s.data, connectNulls: false,
    ...(spec.type === "line" && { showSymbol: false, lineStyle: { width: 2, type: s.style || "solid" },
      ...(spec.series.length === 1 && { areaStyle: { opacity: 0.1 } }),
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

