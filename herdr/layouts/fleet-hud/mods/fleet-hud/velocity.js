// Right panel: Velocity & Fabric Health.
function render(data) {
  const v = data.velocity || {};
  const dash = (x) => (x === null || x === undefined ? "-" : String(x));
  const rows = [
    "landings/24h " + dash(v.landings_24h) + " " + (v.sparkline || ""),
    "capacity " + dash(v.capacity_active),
    "queue " + dash(v.queue_depth),
    "repair rate " + dash(v.repair_rate),
    "cost " + dash(v.cost_today) + " / " + dash(v.budget),
  ];
  const need = data.need_you || 0;
  const kids = data.error ? [{ type: "text", value: data.error, colour: "crimson" }] : [];
  rows.forEach((r) => kids.push({ type: "text", value: r }));
  if (need > 0) kids.push({ type: "badge", value: "[" + need + " NEED YOU]", colour: "crimson" });
  return { type: "column", children: kids };
}

module.exports = { render };
