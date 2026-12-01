import { View, div } from 'gpui-kit';
import { v_flex, h_flex } from 'gpui-base';
import { exec, theme, checking, readTextFile, home } from 'herdr';

const EMPTY = { caretakers: [], tiles: [], velocity: {}, need_you: 0 };
const TABS = ['summary', 'findings', 'console'];

// The one place the mod knows where the CLI writes the HUD file (docs/fleet-hud.md).
const HUD_PATH = '/.local/state/fleet-switchboard/hud.json';

function withError(msg) {
  return { ...EMPTY, error: msg };
}

function parseHud(raw) {
  try {
    const d = JSON.parse(raw);
    return d && typeof d === 'object' ? { ...EMPTY, ...d } : withError('hud.json unreadable: not an object');
  } catch (e) {
    return withError('hud.json unreadable: ' + (e && e.message));
  }
}

function text(s, size, color) {
  return div().text_size(size).text_color(color).truncate().child(String(s));
}

function keySquare(key, accent) {
  const k = key || {};
  const c = k.colour || accent || theme().accent;
  const sq = div().w(12).h(12).rounded(2).border(1).border_color(c);
  if (k.shape === 'ring') return sq.rounded(5).border(2);
  return k.shape === 'hollow' ? sq : sq.bg(c);
}

function panel(title, body) {
  const head = div().text_size(9).text_color(theme().muted).font_semibold().truncate().child(title);
  return v_flex().h_full().gap(2).p(6).bg(theme().surface).border(1).border_color(theme().border).rounded(8)
    .child(head).child(body);
}

function caretakerRow(c) {
  return h_flex().gap(6).items_center().w(152)
    .child(keySquare(c.key, c.accent))
    .child(text(c.name || '', 13, theme().foreground));
}

function caretakerStrip(data) {
  const list = (data.caretakers || []).slice(0, 12);
  return panel('CARETAKERS', h_flex().flex_wrap().gap(2).flex_1().content_start()
    .children(list.map(caretakerRow))).w(340);
}

function tileBox(t, view) {
  const fill = t.fill || theme().muted;
  return div().id('tile-' + t.id).w(16).h(16).rounded(4).bg(fill)
    .border(2).border_color(t.border || theme().border)
    .on_hover((on, cx) => { view.setHover(on ? t : null); cx.notify(); })
    .on_click((_e, cx) => { view.select(t.id); cx.notify(); });
}

function legend(tiles) {
  const n = { working: 0, queued: 0, landed: 0 };
  for (const t of tiles || []) if (t && Object.prototype.hasOwnProperty.call(n, t.status)) n[t.status] += 1;
  return n.working + ' working \u00b7 ' + n.queued + ' queued \u00b7 ' + n.landed + ' landed';
}

function tileGrid(data, view) {
  const grid = h_flex().flex_1().flex_wrap().gap(3).p(2).content_start()
    .children((data.tiles || []).map((t) => tileBox(t, view)));
  const line = view.hoveredTile ? (view.hoveredTile.tooltip || '') : legend(data.tiles);
  return panel('WORK', v_flex().flex_1().child(grid).child(text(line, 11, theme().muted))).flex_1();
}

function fmt_pct(x) {
  if (x === null || x === undefined || Number.isNaN(Number(x))) return '—';
  const n = Number(x);
  return Math.round(n > 1.5 ? n : n * 100) + '%';
}

function fmt_count(x) {
  return x === null || x === undefined || Number.isNaN(Number(x)) ? '—' : String(Math.round(Number(x)));
}

function fmt_money(cost, budget) {
  const has = (x) => x !== null && x !== undefined && !Number.isNaN(Number(x));
  if (!has(cost) && !has(budget)) return '—';
  if (!has(budget)) return '$' + Math.round(Number(cost));
  return (has(cost) ? '$' + Math.round(Number(cost)) : '—') + ' / $' + Math.round(Number(budget));
}

function pulseLine(label, value) {
  return h_flex().justify_between().gap(4)
    .child(text(label, 12, theme().muted)).child(text(value, 12, theme().foreground));
}

function spark(values) {
  const bars = '▁▂▃▄▅▆▇█';
  const vs = Array.isArray(values) ? values : [];
  const max = Math.max(1, ...vs);
  return vs.map((v) => bars[Math.min(7, Math.floor((v / max) * 7))]).join('');
}

function needPill(n) {
  return div().px(6).py(1).rounded(8).bg(theme().blocked).font_semibold()
    .child(text('[' + n + ' NEED YOU]', 10, theme().foreground));
}

function velocityPanel(data) {
  const v = data.velocity || {};
  const need = data.need_you || v.need_you || 0;
  return panel('VELOCITY', v_flex().gap(1)
    .child(pulseLine('landings 24h', fmt_count(v.landings_24h) + ' ' + spark(v.sparkline)))
    .child(pulseLine('capacity', fmt_count(v.capacity_active)))
    .child(pulseLine('queue', fmt_count(v.queue_depth)))
    .child(pulseLine('repair', fmt_pct(v.repair_rate)))
    .child(pulseLine('cost', fmt_money(v.cost_today, v.budget)))
    .when(need > 0, (d) => d.child(needPill(need)))).w(300);
}

function tabButton(name, view) {
  const on = view.activeTab === name;
  return div().id('tab-' + name).px(6).py(1).rounded(4).bg(on ? theme().accent : theme().surface)
    .child(text(name, 10, theme().foreground)).on_click((_e, cx) => { view.setTab(name); cx.notify(); });
}

function inspectorFor(data, id) {
  const all = data.inspectors || {};
  return all[id] || null;
}

function stageTimeline(insp) {
  const stages = (insp && insp.stages) || [];
  return h_flex().gap(2).children(stages.map((s, i) => text(String(s.name || s) + (i < stages.length - 1 ? ' >' : ''), 10, theme().muted)));
}

function tabBody(tile, insp, tab) {
  if (tab === 'findings') {
    const f = (insp && insp.findings) || [];
    return f.length ? v_flex().children(f.map((x) => text(String(x), 10, theme().foreground)))
      : text('no findings loaded', 10, theme().muted);
  }
  if (tab === 'console') {
    return text((insp && insp.console) || 'no console loaded', 10, theme().muted);
  }
  const reason = (insp && insp.exit_reason) || tile.exit_reason || 'none';
  return v_flex().child(text((tile.tooltip || tile.id) + ' [' + (tile.status || '?') + ']', 10, theme().foreground))
    .child(text('exit reason: ' + reason, 10, theme().muted));
}

function inspector(data, view) {
  const tile = (data.tiles || []).find((t) => t.id === view.selectedTileId) || { id: view.selectedTileId };
  const insp = inspectorFor(data, tile.id);
  const head = h_flex().gap(6).items_center()
    .child(div().id('back').px(6).py(1).rounded(4).border(1).border_color(theme().border)
      .child(text('<- Grid', 10, theme().foreground)).on_click((_e, cx) => { view.select(null); cx.notify(); }))
    .child(stageTimeline(insp))
    .children(TABS.map((t) => tabButton(t, view)));
  return v_flex().size_full().gap(4).p(4).child(head).child(tabBody(tile, insp, view.activeTab));
}

function dashboard(data, view) {
  return h_flex().flex_1().gap(6)
    .child(caretakerStrip(data)).child(tileGrid(data, view)).child(velocityPanel(data));
}

export default class FleetHud extends View {
  init(_props, cx) {
    this.data = EMPTY;
    this.selectedTileId = null;
    this.activeTab = 'summary';
    this.hoveredTile = null;
    if (checking()) return;
    cx.timer.every(5000, (cx2) => this.refresh(cx2));
    this.refresh(cx);
  }

  refresh(cx) {
    cx.spawn(async (cx) => {
      let err = null;
      try {
        await exec('fleet-switchboard', ['hud', '--write']);
      } catch (e) {
        err = 'fleet-switchboard hud --write failed: ' + (e && e.message);
      }
      let data = EMPTY;
      try {
        const raw = await readTextFile(home() + HUD_PATH);
        data = raw ? parseHud(raw) : EMPTY;
      } catch (e) {
        data = withError('hud.json unreadable: ' + (e && e.message)); // an empty HUD, with the cause shown
      }
      this.data = err && !data.error ? { ...data, error: err } : data;
      cx.notify();
    });
  }

  select(id) {
    this.selectedTileId = id;
    this.activeTab = 'summary';
  }

  setTab(name) {
    this.activeTab = name;
  }

  setHover(tile) {
    this.hoveredTile = tile;
  }

  render(_cx) {
    const body = this.selectedTileId ? inspector(this.data, this) : dashboard(this.data, this);
    const err = this.data.error;
    return v_flex().size_full().pt(26).px(12).pb(10).bg(theme().background).border_color(theme().border)
      .when(!!err, (d) => d.child(text(err, 10, theme().foreground)))
      .child(body);
  }
}
