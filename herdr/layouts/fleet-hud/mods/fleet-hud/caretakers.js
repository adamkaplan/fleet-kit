// Left panel: two columns of up to 12 square keys plus the name. Shape carries the state, not text:
// solid or pulsing = busy, hollow = idle, crimson ring = stuck.
const MAX_KEYS = 12;

function keyNode(c) {
  const k = c.key || {};
  const hollow = k.shape === "hollow";
  return {
    type: "box",
    style: {
      width: 14, height: 14,
      background: hollow ? "transparent" : (k.colour || c.accent || "#888"),
      border: k.shape === "ring" ? "2px solid crimson" : "1px solid " + (c.accent || "#888"),
      animation: k.pulse ? "pulse" : undefined,
    },
  };
}

function render(data) {
  const all = data.caretakers || [];
  const kids = all.slice(0, MAX_KEYS).map((c) => ({
    type: "row", tooltip: c.repo || c.name,
    children: [keyNode(c), { type: "text", value: c.name }],
  }));
  if (all.length > MAX_KEYS) kids.push({ type: "text", value: "+" + (all.length - MAX_KEYS) + " more" });
  return { type: "grid", columns: 2, children: kids };
}

module.exports = { render, keyNode, MAX_KEYS };
