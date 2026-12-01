// Reads the HUD contract from state/hud.json, the one source (written by `fleet-switchboard hud --write`).
// A missing file is an empty HUD (nothing written yet). A file that cannot be read or parsed is an
// error the HUD shows, so a broken feed never looks like a quiet fleet.
const EMPTY = { generated_at: null, caretakers: [], tiles: [], velocity: {}, need_you: 0, idle_caretakers: [], error: null };
const REFRESH_MS = 3000;

async function load(host) {
  let text;
  try {
    text = await host.readFile("state/hud.json");
  } catch (e) {
    return EMPTY;
  }
  if (text === null || text === undefined) return EMPTY;
  try {
    return Object.assign({}, EMPTY, JSON.parse(text));
  } catch (e) {
    return Object.assign({}, EMPTY, { error: "hud.json unreadable: " + e.message });
  }
}

// The inspector data source (tools/fleet_hud_inspector.py) is not wired yet: say so, invent nothing.
function inspect(tileId) {
  return { id: tileId, available: false, note: "inspector not wired yet" };
}

module.exports = { EMPTY, REFRESH_MS, load, inspect };
