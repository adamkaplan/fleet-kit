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
  const sq = div().w(10).h(10).rounded(2).border(1).border_color(c);
  if (k.shape === 'ring') return sq.rounded(5).border(2);
  return k.shape === 'hollow' ? sq : sq.bg(c);
}

function panel(title, body) {
  const head = div().text_size(9).text_color(theme().muted).font_semibold().truncate().child(title);
  return v_flex().h_full().gap(2).p(6).bg(theme().surface).border(1).border_color(theme().border).rounded(8)
    .child(head).child(body);
}

function caretakerRow(c) {
  return h_flex().gap(4).items_center().w(116)
    .child(keySquare(c.key, c.accent))
    .child(text(c.name || '', 10, theme().foreground));
}

function caretakerStrip(data) {
  const list = (data.caretakers || []).slice(0, 12);
  return panel('CARETAKERS', h_flex().flex_wrap().gap(2).flex_1().content_start()
    .children(list.map(caretakerRow))).w(250);
}

function tileBox(t, view) {
  const fill = t.fill || theme().muted;
  return div().id('tile-' + t.id).w(20).h(20).rounded(5).bg(fill)
    .border(2).border_color(t.border || theme().border)
    .on_hover((on, cx) => { view.setHover(on ? t : null); cx.notify(); })
    .on_click((_e, cx) => { view.select(t.id); cx.notify(); });
}

function tileGrid(data, view) {
  const grid = h_flex().flex_1().flex_wrap().gap(3).p(2).content_start()
    .children((data.tiles || []).map((t) => tileBox(t, view)));
  const tip = view.hoveredTile ? text(view.hoveredTile.tooltip || '', 10, theme().foreground) : null;
  return panel('WORK', v_flex().flex_1().child(grid).when(!!tip, (d) => d.child(tip))).flex_1();
}

function pulseLine(label, value) {
  return h_flex().justify_between().gap(4)
    .child(text(label, 10, theme().muted)).child(text(value, 10, theme().foreground));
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
    .child(pulseLine('landings 24h', String(v.landings_24h ?? 0) + ' ' + spark(v.sparkline)))
    .child(pulseLine('capacity', String(v.capacity_active ?? 0)))
    .child(pulseLine('queue', String(v.queue_depth ?? 0)))
    .child(pulseLine('repair', String(v.repair_rate ?? 0)))
    .child(pulseLine('cost', String(v.cost_today ?? 0) + ' / ' + String(v.budget ?? 0)))
    .when(need > 0, (d) => d.child(needPill(need)))).w(230);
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
