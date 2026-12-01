// Centre panel after a tile click: the Work Inspector. Four one-line rows so it fits the 160px band.
const TABS = ["Summary", "Findings", "Console"];

function oneLine(s) {
  const t = String(s || "").split("\n")[0];
  return t.length > 120 ? t.slice(0, 119) + "..." : t;
}

function render(info, tab, handlers) {
  const back = { type: "button", label: "Back", onClick: handlers.back };
  if (!info.available) {
    return { type: "column", children: [back, { type: "text", value: info.note }] };
  }
  const m = info.metadata || {};
  const body = { Summary: info.summary, Findings: (info.findings || [])[0], Console: info.console }[tab];
  const tabs = TABS.map((t) => ({ type: "button", label: t, onClick: () => handlers.tab(t) }));
  return {
    type: "column",
    children: [
      { type: "row", children: [back].concat(tabs) },
      { type: "row", children: (info.stages || []).map((s) => ({ type: "text", value: s })) },
      { type: "text", value: oneLine(Object.keys(m).map((k) => k + " " + m[k]).concat(info.exit_reason || [], info.artifacts || []).join("  ")) },
      { type: "text", value: oneLine(body) },
    ],
  };
}

module.exports = { render, TABS };
