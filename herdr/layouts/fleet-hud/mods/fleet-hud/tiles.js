// Centre panel: the Work Tile Grid. Fill = status, border = caretaker accent, tooltip = summary.
function tileNode(t, onClick) {
  return {
    type: "box", tooltip: t.tooltip,
    style: { width: 18, height: 18, radius: 4, background: t.fill, border: "2px solid " + (t.border || "#888") },
    onClick: () => onClick(t.id),
  };
}

function render(data, onClick) {
  return { type: "wrap", gap: 3, children: (data.tiles || []).map((t) => tileNode(t, onClick)) };
}

module.exports = { render, tileNode };
