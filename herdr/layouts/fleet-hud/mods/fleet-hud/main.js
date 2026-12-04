import { View, div } from 'gpui-kit';
import { v_flex, h_flex } from 'gpui-base';
import { exec, theme, checking, readTextFile, home } from 'herdr';

// The one type scale: primary rows 13, titles and tab labels 14, secondary 12, card headers 11.
const FS = { primary: 13, title: 14, secondary: 12, label: 11 };
const FINDINGS_MAX = 4000;
const HOVER_H = 80;

const EMPTY = { caretakers: [], tiles: [], velocity: {}, need_you: 0 };
const TABS = ['summary', 'findings', 'console'];
const CARETAKER_TABS = ['charter', 'work'];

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
  return div().min_w(0).overflow_hidden().text_size(size).text_color(color).truncate().child(String(s));
}

// charter:begin
// A pure charter parser: no imports, never throws. Result: {purpose, success, asks, titleHint}.
const CHARTER_MAX = 20000;
const RE_PURPOSE = /purpose|scope|mission|owns|intent/i;
const RE_SUCCESS = /success|okr|done when|\bgoals?\b|definition of done|acceptance/i;
const RE_ASKS = /\basks?\b|backlog|open (items|work)|todo|roadmap/i;
const RE_FENCE = /^\s*(```|~~~)/;
const RE_BULLET = /^\s*(?:[-*]|\d+[.\x29])\s+(.*)$/;
const RE_KEY = /^\s*[\w.-]+:(\s|$)/;

// Plain text: HTML comments, links, emphasis and backticks removed, spaces collapsed, cut to `limit`.
function clean(text, limit) {
  let s = String(text === null || text === undefined ? '' : text);
  s = s.replace(/<!--[\s\S]*?-->/g, '').replace(/!?\[([^\x5d]*)\]\([^\x29]*\)/g, '$1');
  s = s.replace(/`+/g, '').replace(/(\*\*|__)(.*?)\1/g, '$2').replace(/\*+/g, '').replace(/\s+/g, ' ').trim();
  return s.length > limit ? s.slice(0, limit - 1).trimEnd() + '\u2026' : s;
}

// The body split at markdown headings (outside code fences): [{level, heading, lines}], the first has no heading.
function sections(body) {
  const out = [{ level: 0, heading: '', lines: [] }];
  let fence = false;
  for (const line of String(body).split('\n')) {
    if (RE_FENCE.test(line)) fence = !fence;
    const m = fence ? null : /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (m) out.push({ level: m[1].length, heading: m[2], lines: [] });
    else out[out.length - 1].lines.push(line);
  }
  return out;
}

// Bullet items (-, *, 1.) of some lines, cleaned, at most `limit`.
function bullets(lines, limit) {
  const out = [];
  for (const l of lines) {
    const m = RE_BULLET.exec(l);
    const item = m ? clean(m[1], 160) : '';
    if (item) out.push(item);
    if (out.length >= limit) break;
  }
  return out;
}

// Paragraphs of some lines: code fences and `---` lines end one, a fence's content is dropped.
function paragraphs(lines) {
  const out = [];
  let cur = [];
  let fence = false;
  const flush = () => { if (cur.length) out.push(cur); cur = []; };
  for (const l of lines) {
    if (RE_FENCE.test(l)) { fence = !fence; flush(); continue; }
    if (fence) continue;
    if (/^\s*$/.test(l) || /^-{3,}\s*$/.test(l)) flush();
    else cur.push(l);
  }
  flush();
  return out;
}

// A block that is only `key: value` lines (YAML or front matter).
function yamlLike(p) {
  return RE_KEY.test(p[0]) && p.every((l) => RE_KEY.test(l) || /^\s+\S/.test(l) || /^\s*-\s/.test(l));
}

// The first paragraph that is prose: no heading line, no YAML block.
function firstParagraph(lines) {
  const prose = paragraphs(lines.filter((l) => !/^#{1,6}\s/.test(l) && !/^\s*(\*\*)?done when/i.test(l))
    .map((l) => l.replace(/^\s*(?:[-*]|\d+[.\x29])\s+/, '')));
  const p = prose.find((x) => !yamlLike(x));
  return p ? clean(p.join(' '), 400) : '';
}

function purposeItem(lines) {
  for (const l of lines) {
    const m = /^\s*(?:[-*]|\d+[.\x29])\s+\*\*([^*]+)\*\*\s*:?\s*(.*)$/.exec(l);
    if (m && /scope|intent|purpose/i.test(m[1])) {
      const t = clean(m[2], 400);
      if (t) return t;
    }
  }
  return '';
}

function doneWhen(lines) {
  const out = [];
  let fence = false;
  for (const l of lines) {
    if (RE_FENCE.test(l)) fence = !fence;
    const m = fence ? null : /^\s*(?:\*\*)?done when:?(?:\*\*)?:?\s*(.+)$/i.exec(l);
    if (m && clean(m[1], 160)) out.push(clean(m[1], 160));
  }
  return out;
}

function pick(secs, re) {
  return secs.find((s) => s.heading && re.test(s.heading)) || null;
}

function parseCharter(body) {
  const none = { purpose: '', success: [], asks: [], titleHint: '' };
  try {
    if (typeof body !== 'string' || !body) return none;
    const text = body.slice(0, CHARTER_MAX).replace(/<!--[\s\S]*?-->/g, '').replace(/\r/g, '');
    const secs = sections(text);
    const all = secs.reduce((a, s) => a.concat(s.lines), []);
    const pur = pick(secs, RE_PURPOSE);
    const suc = pick(secs, RE_SUCCESS);
    const ask = pick(secs, RE_ASKS);
    const h1 = secs.find((s) => s.level === 1);
    const purpose = (pur && firstParagraph(pur.lines)) || purposeItem(all) || firstParagraph(all);
    const success = (suc ? bullets(suc.lines, 8) : []).concat(doneWhen(all)).slice(0, 8);
    return { purpose, success, asks: ask ? bullets(ask.lines, 8) : [], titleHint: h1 ? clean(h1.heading, 160) : '' };
  } catch (e) {
    return { ...none, error: String((e && e.name) || 'error').slice(0, 100) };
  }
}
// charter:end

// Free text shown on the hover card is cut so the card never outgrows the WORK card.
function truncate(s, max = 72) {
  if (typeof s !== 'string' || !s) return '';
  if (s.length <= max) return s;
  return s.slice(0, max - 1).trimEnd() + '\u2026';
}

function keySquare(key, accent) {
  const k = key || {};
  const c = k.colour || accent || theme().accent;
  const sq = div().w(12).h(12).rounded(2).border(1).border_color(c);
  if (k.shape === 'ring') return sq.rounded(5).border(2);
  return k.shape === 'hollow' ? sq : sq.bg(c);
}

function panel(title, body, hovered) {
  const head = div().text_size(FS.label).text_color(theme().muted).font_semibold().truncate().child(hovered || title);
  return v_flex().h_full().gap(2).p(6).bg(theme().surface).border(1).border_color(theme().border).rounded(8)
    .child(head).child(body);
}

function task_name(raw) {
  return String(raw || '').replace(/^ses_/, '').replace(/_\d{10,}(_\d+)?$/, '');
}

// The Caretaker owning a tile: the one named in tile.owner.
function ownerOf(tile, list) {
  if (!tile) return null;
  return (list || []).find((c) => c && tile.owner && c.name === tile.owner) || null;
}

function caretakerRow(c, owner, view) {
  const t = theme();
  const highlighted = c === owner || (view && view.hoveredCaretakerId === c.name);
  const accent = c.accent;
  // Same box on every row: only colours change on hover, so nothing reflows.
  return h_flex().id('ct-' + c.name).border(1).rounded(4).px(6).py(2).gap(6).items_center().w(166)
    .border_color(highlighted ? accent : t.surface)
    .bg(highlighted ? t.background : t.surface)
    .child(keySquare(c.key, accent))
    .child(text(c.name || '', FS.primary, t.foreground))
    .on_hover((on, cx) => { view.hoveredCaretakerId = on ? c.name : (view.hoveredCaretakerId === c.name ? null : view.hoveredCaretakerId); cx.notify(); })
    .on_click((_e, cx) => { view.selectedCaretakerId = c.name; view.selectedTileId = null; view.loadCharter(c, cx); cx.notify(); });
}

function caretakerStrip(data, view) {
  const list = (data.caretakers || []).slice(0, 12);
  const owner = ownerOf(view && view.hoveredTile, list);
  return panel('CARETAKERS', h_flex().flex_wrap().gap(2).flex_1().content_start()
    .children(list.map((c) => caretakerRow(c, owner, view)))).w(364);
}

function tileBox(t, view) {
  const fill = t.fill || theme().muted;
  return div().id('tile-' + t.id).w(16).h(16).rounded(4).bg(fill)
    .border(2).border_color(t.border || theme().border)
    .on_hover((on, cx) => { view.setHover(on ? t : null); cx.notify(); })
    .on_click((_e, cx) => { view.select(t.id, cx); cx.notify(); });
}

const PIP_ROW_H = 5;
const MAX_PIPS = 3;

// 'attempt N' plus how many older attempts failed (stuck/failed).
function attemptLabel(tile) {
  const prior = (tile && Array.isArray(tile.prior_attempts)) ? tile.prior_attempts : [];
  const n = Number(tile && tile.attempt) || prior.length + 1;
  const failed = prior.filter((a) => a && (a.status === 'stuck' || a.status === 'failed')).length;
  return 'attempt ' + n + (failed > 0 ? ' \u00b7 ' + failed + ' prior failed' : '');
}

// Muted mini-pips for older attempts: never the status fill, never crimson.
function attemptPips(t) {
  const prior = Array.isArray(t.prior_attempts) ? t.prior_attempts : [];
  const th = theme();
  const row = h_flex().h(PIP_ROW_H).min_h(PIP_ROW_H).gap(1).items_center()
    .children(prior.slice(0, MAX_PIPS).map((a) => div().w(5).h(5).rounded(2).bg(a && a.status === 'stuck' ? th.muted : th.dim)));
  return prior.length > MAX_PIPS ? row.child(text('+' + (prior.length - MAX_PIPS), FS.label, th.muted)) : row;
}

// One cell per logical item; the pip row height is reserved for every tile so nothing shifts.
function tileCell(t, view) {
  return v_flex().h(16 + 2 + PIP_ROW_H).min_h(16 + 2 + PIP_ROW_H).gap(2)
    .child(tileBox(t, view)).child(attemptPips(t));
}

function legend(tiles) {
  const n = { working: 0, queued: 0, landed: 0 };
  for (const t of tiles || []) if (t && Object.prototype.hasOwnProperty.call(n, t.status)) n[t.status] += 1;
  return n.working + ' working \u00b7 ' + n.queued + ' queued \u00b7 ' + n.landed + ' landed';
}

function previewCard(t, data) {
  const title = truncate(task_name(t.title || t.id), 40);
  const round = t.round;
  const repo = truncate(t.repo, 40);
  const extra = [truncate(t.branch, 40), t.sha && String(t.sha).slice(0, 7), truncate(t.exit_reason)].filter(Boolean);
  const owner = ownerOf(t, data.caretakers);
  const roundBadge = round === null || round === undefined ? null : div().px(6).rounded(4).border(1)
    .border_color(theme().border).child(text('R' + round, FS.label, theme().muted));
  const pill = div().px(6).rounded(8).bg(t.fill || theme().muted).child(text(t.status || '?', FS.label, theme().background));
  const head0 = h_flex().gap(6).items_center()
    .child(div().flex_1().min_w(0).overflow_hidden().text_size(FS.title).text_color(theme().foreground).font_semibold().truncate().child(title))
    .child(pill);
  const head = roundBadge ? head0.child(roundBadge) : head0;
  const dot = div().w(8).h(8).rounded(4).bg((owner && owner.accent) || t.border || theme().muted);
  const meta = [repo].concat(extra).filter(Boolean).join(' \u00b7 ');
  const sub = h_flex().gap(6).items_center().child(dot)
    .child(div().flex_1().min_w(0).overflow_hidden().text_size(FS.secondary).text_color(theme().foreground).truncate().child(meta))
    .child(text('Click to inspect', FS.secondary, theme().muted));
  return v_flex().min_w(0).overflow_hidden().gap(2).p(4).bg(theme().background).rounded(4).border(1).border_color(t.border || theme().border)
    .child(head).child(sub)
    .when(Array.isArray(t.prior_attempts) && t.prior_attempts.length > 0, (d) => d.child(text(attemptLabel(t), FS.secondary, theme().muted)));
}

// The one lookup of the hovered Caretaker; null for no id or an unknown one.
function hoveredCaretaker(caretakers, id) {
  return id ? (caretakers || []).find((x) => x && x.name === id) || null : null;
}

// All tiles, or only the hovered Caretaker's (the work-tab ownership rule); an unknown id shows all.
function visibleTiles(tiles, caretakers, hoveredCaretakerId) {
  const all = tiles || [];
  const c = hoveredCaretaker(caretakers, hoveredCaretakerId);
  return c ? workOf(c, { tiles: all }) : all;
}

function tileGrid(data, view) {
  const hc = hoveredCaretaker(data.caretakers, view.hoveredCaretakerId);
  const tiles = visibleTiles(data.tiles, data.caretakers, view.hoveredCaretakerId);
  const hovered = hc ? 'WORK · ' + hc.name : null;
  // Same box filtered or not: flex_1 with a minimum height, tiles wrap inside it.
  const grid = h_flex().flex_1().min_h(0).min_w(0).overflow_hidden().flex_wrap().gap(3).p(2).content_start()
    .children(tiles.length || !hc ? tiles.map((t) => tileCell(t, view)) : [text('no work tiles', FS.secondary, theme().muted)]);
  const shown = view.hoveredTile ? previewCard(view.hoveredTile, data) : text(legend(tiles), FS.label, theme().muted);
  // Reserved slot: the same box whether the card or the legend is in it, so the grid never shifts.
  const low = div().id('hover-slot').h(HOVER_H).min_h(HOVER_H).min_w(0).overflow_hidden().child(shown);
  return panel('WORK', v_flex().flex_1().min_w(0).overflow_hidden().child(grid).child(low), hovered).min_w(0).overflow_hidden().flex_1();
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

// Pure: the text the SWARM card shows, from hud.swarm (null -> null). Kind colours are chosen in swarmCard.
function swarmLines(swarm) {
  if (!swarm || typeof swarm !== 'object') return null;
  const seats = Array.isArray(swarm.seats) ? swarm.seats : [];
  const board = Array.isArray(swarm.board) ? swarm.board : [];
  const c = swarm.cost;
  const has = (x) => x !== null && x !== undefined && !Number.isNaN(Number(x));
  const num = (x) => (has(x) ? String(Math.round(Number(x) * 100) / 100) : '\u2014');
  return {
    title: 'SWARM \u00b7 ' + truncate(String(swarm.project || ''), 24),
    seats: seats.slice(0, 2).map((x) => ({ id: truncate(String(x.id), 20), role: truncate(String(x.role || ''), 20) })),
    more: Math.max(0, seats.length - 2),
    board: board.slice(0, 3).map((e) => ({ kind: String(e.kind), text: '[' + e.kind + '] ' + truncate(String(e.text || ''), 60) })),
    cost: c ? ['exec ' + num(c.execution_cost) + ' \u00b7 coord ' + num(c.coordination_cost) + ' (' + fmt_pct(c.coordination_share) + ')',
      'cache hit ' + fmt_pct(c.cache_hit_ratio)] : [],
  };
}

function swarmCard(hud) {
  const th = theme();
  const L = swarmLines(hud.swarm);
  const kindColour = { obs: th.muted, claim: th.accent, done: th.done, ruled_out: th.dim };
  const block = (name) => text(name, FS.label, th.muted);
  const body = v_flex().flex_1().min_w(0).overflow_hidden().gap(1)
    .child(block('SEATS'));
  for (const x of L.seats) {
    body.child(h_flex().min_w(0).overflow_hidden().gap(4).child(keySquare(null, th.accent))
      .child(text(x.id + (x.role ? ' ' + x.role : ''), FS.secondary, th.foreground)));
  }
  if (L.more) body.child(text('+' + L.more + ' more', FS.secondary, th.muted));
  body.child(block('BOARD FEED'));
  for (const e of L.board) body.child(text(e.text, FS.secondary, kindColour[e.kind] || th.muted));
  for (const line of L.cost) body.child(text(line, FS.secondary, th.foreground));
  return panel(L.title, body).w(280).min_w(0).overflow_hidden();
}

function pulseLine(label, value) {
  return h_flex().justify_between().gap(4)
    .child(text(label, FS.primary, theme().muted)).child(text(value, FS.primary, theme().foreground));
}

function spark(values) {
  const bars = '▁▂▃▄▅▆▇█';
  const vs = Array.isArray(values) ? values : [];
  const max = Math.max(1, ...vs);
  return vs.map((v) => bars[Math.min(7, Math.floor((v / max) * 7))]).join('');
}

function needPill(n) {
  return div().px(6).py(1).rounded(8).bg(theme().blocked).font_semibold()
    .child(text('[' + n + ' NEED YOU]', FS.label, theme().foreground));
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
    .when(need > 0, (d) => d.child(needPill(need)))).w(320);
}

function tabButton(name, view) {
  const on = view.activeTab === name;
  return div().id('tab-' + name).px(6).py(1).rounded(4).bg(on ? theme().accent : theme().surface)
    .child(text(name, FS.title, theme().foreground)).on_click((_e, cx) => { view.setTab(name, cx); cx.notify(); });
}

function inspectorFor(data, id) {
  const all = data.inspectors || {};
  return all[id] || null;
}

function stageTimeline(insp) {
  const stages = (insp && insp.stages) || [];
  return h_flex().gap(2).children(stages.map((s, i) => text(String(s.name || s) + (i < stages.length - 1 ? ' >' : ''), FS.secondary, theme().muted)));
}

function tabState(view, kind, id) {
  return ((kind === 'console' ? view.consoles : view.findings) || {})[id];
}

function scrollBody(tile, view, kind) {
  const state = tabState(view, kind, tile.id);
  if (state === undefined || state === 'loading') return text(kind === 'console' ? 'loading console\u2026' : 'loading findings\u2026', FS.primary, theme().muted);
  return div().id(kind + '-body').flex_1().overflow_y_scroll()
    .child(v_flex().children(String(state).split('\n').map((l) => div().text_size(FS.primary)
      .text_color(theme().foreground).child(l === '' ? ' ' : l))));
}

// One line naming why the session ended, from the fetched findings text.
function reasonFromFindings(state) {
  if (!state || state === 'loading' || String(state).startsWith('findings unavailable')) return null;
  const line = String(state).split('\n').find((l) => /reason=|FAILED:|Unresolved council finding/.test(l));
  return line ? line.trim().slice(0, 100) : null;
}

function tabBody(tile, insp, view) {
  const tab = view.activeTab;
  if (tab === 'findings' || tab === 'console') return scrollBody(tile, view, tab);
  const reason = (insp && insp.exit_reason) || tile.exit_reason || tile.reason
    || reasonFromFindings((view.findings || {})[tile.id]) || '\u2014';
  return v_flex().child(text((tile.tooltip || tile.id) + ' [' + (tile.status || '?') + ']', FS.primary, theme().foreground))
    .child(text('exit reason: ' + reason, FS.primary, theme().muted));
}

function priorList(prior, primary, view) {
  const th = theme();
  const n = Number(primary.attempt) || prior.length + 1;
  return v_flex().gap(1).child(text(attemptLabel(primary), FS.secondary, th.muted))
    .children(prior.map((a, i) => h_flex().id('prior-' + a.id).gap(6).items_center().px(6).py(1).rounded(4).border(1).border_color(th.dim)
      .on_click((_e, cx) => { view.selectedTileId = a.id; view.activeTab = 'summary'; view.loadTab('findings', a.id, cx); cx.notify(); })
      .child(text(truncate(task_name(a.id), 40), FS.secondary, th.muted))
      .child(div().px(6).rounded(8).border(1).border_color(th.dim).child(text(a.status || '?', FS.label, th.muted)))
      .child(text('attempt ' + Math.max(1, n - 1 - i), FS.secondary, th.muted))));
}

function inspector(data, view) {
  const primary = (data.tiles || []).find((t) => t.id === (view.selectedPrimaryId || view.selectedTileId)) || { id: view.selectedTileId };
  const prior = Array.isArray(primary.prior_attempts) ? primary.prior_attempts : [];
  const onPrior = view.selectedTileId !== primary.id ? prior.find((a) => a.id === view.selectedTileId) : null;
  const tile = onPrior || primary;
  const insp = inspectorFor(data, tile.id);
  const head = h_flex().gap(6).items_center()
    .child(backButton(view))
    .child(stageTimeline(insp))
    .children(TABS.map((t) => tabButton(t, view)));
  return v_flex().size_full().gap(2).p(2).child(head)
    .when(!!onPrior, (d) => d.child(div().id('back-to-latest').on_click((_e, cx) => { view.selectedTileId = primary.id; view.activeTab = 'summary'; view.loadTab('findings', primary.id, cx); cx.notify(); })
      .child(text('prior attempt \u00b7 back to latest', FS.secondary, theme().muted))))
    .child(tabBody(tile, insp, view))
    .when(!onPrior && prior.length > 0, (d) => d.child(priorList(prior, primary, view)));
}

function backButton(view) {
  return div().id('back').px(6).py(1).rounded(4).border(1).border_color(theme().border)
    .child(text('[<- Grid]', FS.secondary, theme().foreground))
    .on_click((_e, cx) => { view.back(cx); cx.notify(); });
}

function caretakerTab(name, view) {
  const on = view.caretakerTab === name;
  return div().id('ctab-' + name).px(6).py(1).rounded(4).bg(on ? theme().accent : theme().surface)
    .child(text(name, FS.title, theme().foreground)).on_click((_e, cx) => { view.caretakerTab = name; cx.notify(); });
}

function charterBody(c, state) {
  const th = theme();
  if (!c.issue || !c.repo) return text('no charter issue linked', FS.primary, th.muted);
  if (state === undefined || state === 'loading') return text('loading charter\u2026', FS.primary, th.muted);
  if (typeof state === 'string') return text(state, FS.primary, th.muted);
  const p = state.parsed || {};
  if (p.error) return text('charter unavailable (parse error: ' + p.error + ')', FS.primary, th.muted);
  const more = p.success.length > 4 ? [text('+' + (p.success.length - 4) + ' more', FS.secondary, th.muted)] : [];
  return v_flex().gap(1)
    .child(div().h(48).overflow_hidden().text_size(FS.primary).text_color(th.foreground).child(p.purpose || state.title || '\u2014'))
    .children(p.success.slice(0, 4).map((s) => text('\u2022 ' + s, FS.secondary, th.foreground)))
    .children(more)
    .child(text('open asks: ' + p.asks.length + ' \u00b7 state: ' + (c.state || '?') + ' \u00b7 rounds: ' + (c.rounds === null || c.rounds === undefined ? '?' : c.rounds), FS.secondary, th.muted));
}

// The work tiles of one Caretaker: the tile's owner is its name (the one owner rule, see ownerOf).
function workOf(c, data) {
  return (data.tiles || []).filter((t) => t && t.owner === c.name);
}

function workBody(c, data, view) {
  const th = theme();
  const tiles = workOf(c, data).slice(0, 6);
  if (!tiles.length) return text('no work tiles', FS.primary, th.muted);
  return v_flex().gap(1).children(tiles.map((t) => h_flex().id('cw-' + t.id).gap(6).items_center().px(6).py(1).rounded(4).border(1).border_color(th.dim)
    .on_click((_e, cx) => { view.select(t.id, cx); cx.notify(); })
    .child(text(truncate(task_name(t.id), 40), FS.secondary, th.foreground))
    .child(div().px(6).rounded(8).border(1).border_color(th.dim).child(text(t.status || '?', FS.label, th.muted)))));
}

function caretakerInspector(data, view) {
  const c = (data.caretakers || []).find((x) => x.name === view.selectedCaretakerId) || { name: view.selectedCaretakerId };
  const ref = c.repo ? c.repo + (c.issue ? '#' + c.issue : '') : '';
  const head = h_flex().gap(6).items_center().child(backButton(view)).child(keySquare(c.key, c.accent))
    .child(text(c.name || '', FS.primary, theme().foreground))
    .child(text(ref, FS.secondary, theme().muted))
    .children(CARETAKER_TABS.map((t) => caretakerTab(t, view)));
  const body = view.caretakerTab === 'work' ? workBody(c, data, view) : charterBody(c, (view.charters || {})[c.name]);
  return v_flex().size_full().gap(2).p(2).child(head).child(body);
}

function dashboard(data, view) {
  const row = h_flex().flex_1().gap(6).child(caretakerStrip(data, view)).child(tileGrid(data, view));
  if (data.swarm) row.child(swarmCard(data)); // not rendered at all without a swarm: the layout is then unchanged
  return row.child(velocityPanel(data));
}

export default class FleetHud extends View {
  init(_props, cx) {
    this.data = EMPTY;
    this.selectedTileId = null;
    this.selectedPrimaryId = null; // the grid tile; selectedTileId may point at one of its prior attempts
    this.activeTab = 'summary';
    this.selectedCaretakerId = null;
    this.caretakerTab = 'charter';
    this.charters = {}; // per Caretaker: 'loading', {title, url, parsed} or 'charter unavailable (...)'
    this.findings = {};
    this.consoles = {};
    this.hoveredTile = null;
    this.hoveredCaretakerId = null;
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

  select(id, cx) {
    this.selectedTileId = id;
    this.selectedPrimaryId = id;
    this.activeTab = 'summary';
    if (id) this.loadTab('findings', id, cx); // the Summary reason reads it; the console loads on its tab
  }

  // Back: from a Work Inspector opened from a Caretaker to that Caretaker Inspector, else to the grid.
  back(cx) {
    if (this.selectedCaretakerId && this.selectedTileId) {
      this.selectedTileId = null;
      this.selectedPrimaryId = null;
    } else {
      this.selectedCaretakerId = null;
      this.select(null, cx);
    }
  }

  // The charter issue, fetched once per Caretaker; a failed fetch is retried on the next click.
  loadCharter(c, cx) {
    if (checking()) return;
    if (!c || !c.issue || !c.repo) return;
    const have = this.charters[c.name];
    if (have === 'loading' || (have !== undefined && !String(have).startsWith('charter unavailable'))) return;
    this.charters[c.name] = 'loading';
    cx.spawn(async (cx) => {
      let out;
      try {
        const res = await exec('gh', ['issue', 'view', String(c.issue), '--repo', c.repo, '--json', 'title,body,url']);
        if (res && res.code) {
          const line = String(res.stderr || '').split('\n')[0].trim().slice(0, 100);
          out = 'charter unavailable (' + (line || 'exit ' + res.code) + ')';
        } else {
          const j = JSON.parse(String((res && res.stdout) || ''));
          out = { title: truncate(String(j.title || ''), 100), url: String(j.url || ''), parsed: parseCharter(j.body) };
        }
      } catch (e) {
        out = 'charter unavailable (' + String((e && e.name) || 'error').slice(0, 100) + ')';
      }
      this.charters[c.name] = out;
      cx.notify();
    });
  }

  setTab(name, cx) {
    this.activeTab = name;
    if ((name === 'findings' || name === 'console') && this.selectedTileId) this.loadTab(name, this.selectedTileId, cx);
  }

  // Fetched once per tile and kind; a failed fetch is retried when the tab is clicked again.
  loadTab(kind, id, cx) {
    const cache = kind === 'console' ? this.consoles : this.findings;
    const bad = kind === 'console' ? 'console unavailable' : 'findings unavailable';
    const have = cache[id];
    if (have === 'loading' || (have !== undefined && !have.startsWith(bad))) return;
    if (checking()) return;
    cache[id] = 'loading';
    cx.spawn(async (cx) => {
      let out;
      try {
        const res = await exec('fleet-switchboard', ['floor', kind, id]);
        if (res && res.code) {
          const line = String(res.stderr || '').split('\n')[0].trim().slice(0, 100);
          out = bad + ' (' + (line || 'exit ' + res.code) + ')';
        } else {
          const body = String((res && res.stdout) || '');
          out = body.length > FINDINGS_MAX ? body.slice(0, FINDINGS_MAX) + '\n\u2026 (clipped)' : body || 'no ' + kind;
        }
      } catch (e) {
        out = bad + ' (' + String((e && e.name) || 'error').slice(0, 100) + ')';
      }
      cache[id] = out;
      cx.notify();
    });
  }

  setHover(tile) {
    this.hoveredTile = tile;
  }

  render(_cx) {
    let body = dashboard(this.data, this);
    if (this.selectedTileId) body = inspector(this.data, this);
    else if (this.selectedCaretakerId) body = caretakerInspector(this.data, this);
    const err = this.data.error;
    return v_flex().size_full().pt(26).px(12).pb(10).bg(theme().background).border_color(theme().border)
      .when(!!err, (d) => d.child(text(err, FS.secondary, theme().foreground)))
      .child(body);
  }
}
