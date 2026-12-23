// Static demo: answers the app's /api calls from fixtures.json. History lasts until reload.
const real = window.fetch.bind(window);
const data = real("fixtures.json").then((r) => r.json());
const messages = [], history = new Map();
const keep = (a, tool, params) => history.set(a.id, { id: a.id, tool: a.tool || tool, params: a.params || params, result: a, created: Date.now() / 1000 });
const reply = (body, status = 200) => new Response(JSON.stringify(body), { status });
const no = (what) => reply({ error: `${what} is not in this demo. Run the app locally to use it.` }, 400);
const canon = (o) => JSON.stringify(Object.keys(o).sort().map((k) => [k, o[k]]));
window.fetch = async (url, options = {}) => {
  if (!String(url).startsWith("/api/")) return real(url, options);
  const fx = await data, path = String(url).slice(4), method = options.method || "GET";
  const body = typeof options.body === "string" ? JSON.parse(options.body) : {};
  if (method === "GET") {
    if (path === "/messages") return reply(messages);
    if (path === "/analyses") return reply([...history.values()].reverse());
    if (path.startsWith("/analyses/")) return reply(history.get(path.split("/")[2]));
    return path in fx.get ? reply(fx.get[path]) : no("That view");
  }
  if (path === "/ask") {
    const r = fx.ask[body.question];
    if (!r) return no("A free-form question (try one of the suggested ones)");
    r.analyses.forEach((a) => keep(a));
    messages.push({ role: "user", content: body.question, meta: {} },
      { role: "assistant", content: r.answer, meta: { ...r, analyses: r.analyses.map((a) => a.id) } });
    return reply(r);
  }
  if (path === "/messages") { messages.length = 0; return reply({ cleared: true }); }
  if (path.startsWith("/tools/")) {
    const tool = path.slice(7);
    const hit = fx.tool.find((t) => t.tool === tool && canon(t.params) === canon(body));
    if (!hit) return no("That combination of settings (leave the other fields on Auto)");
    keep(hit.result, tool, body);
    return reply(hit.result);
  }
  const replay = path.match(/^\/analyses\/(.+)\/replay$/);
  if (replay && fx.replay[replay[1]]) return reply(fx.replay[replay[1]]);
  return no(path === "/report" ? "Report download" : "Changing data");
};
