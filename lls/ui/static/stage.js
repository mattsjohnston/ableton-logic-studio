// Stage Deck: a personal live-performance screen. One frame (top bar + a black screen), views made of widgets on a grid.
// The position comes from /api/show/state (AbletonOSC via the UI server); between polls the clock runs locally from tempo,
// so beats, bars and cues never wait on Wi-Fi. Layouts live in stage.json (via /api/stage/layouts), device settings in localStorage.
import { WIDGETS, WIDGET_ORDER, MINS, esc } from './stage-widgets.js';
import { resolve, firstFree, resizeRect, moveRect, deriveNarrow, cellPx, uid, WIDE_COLS, NARROW_COLS } from './stage-grid.js';

const $ = (s, r = document) => r.querySelector(s);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const store = {
  get(k, d) { try { const v = localStorage.getItem('stage.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('stage.' + k, JSON.stringify(v)); } catch { /* private mode */ } },
};
const Q = new URLSearchParams(location.search);

// ------------------------------------------------------------------ themes (all dark: this is for a stage)
const THEMES = {
  coral: { name: 'Graphite · Coral', acc: '#e8694f', acc2: '#8fb0ff', acc3: '#d9c7a3', swatch: ['#e8694f', '#8fb0ff', '#d9c7a3'] },
  amber: { name: 'Graphite · Amber', acc: '#ffb347', acc2: '#7fc4ff', acc3: '#e4d3a8', swatch: ['#ffb347', '#7fc4ff', '#e4d3a8'] },
  ice: { name: 'Graphite · Ice', acc: '#9fdcff', acc2: '#ffd08a', acc3: '#c9c3ff', swatch: ['#9fdcff', '#ffd08a', '#c9c3ff'] },
  mono: { name: 'Mono', acc: '#f2f2f0', acc2: '#b5b5ba', acc3: '#85858b', swatch: ['#f2f2f0', '#b5b5ba', '#85858b'] },
};

// ------------------------------------------------------------------ preset views (what a performer gets before customising)
const W = (type, x, y, w, h, opts = {}) => ({ id: uid(), type, x, y, w, h, opts });
function presets(who, isKeys) {
  const perform = isKeys
    ? [W('overview', 0, 0, 12, 2), W('section', 0, 2, 4, 3), W('next', 4, 2, 3, 3), W('chord', 7, 2, 5, 3), W('runway', 0, 5, 12, 3), W('keys', 0, 8, 12, 4)]
    : [W('overview', 0, 0, 12, 2), W('section', 0, 2, 6, 4), W('next', 6, 2, 6, 4), W('chord', 0, 6, 4, 3), W('parts', 4, 6, 4, 3), W('pads', 8, 6, 4, 3), W('runway', 0, 9, 12, 3)];
  return [
    { id: 'perform', name: 'Perform', wide: perform },
    { id: 'pads', name: 'Pads', wide: [W('pads', 0, 0, 8, 6, { set: 'backing' }), W('pads', 8, 0, 4, 3, { set: 'cues' }), W('section', 8, 3, 4, 3), W('overview', 0, 6, 12, 2), W('sections', 0, 8, 12, 2)] },
    { id: 'ring', name: 'Ring', wide: [W('ring', 0, 0, 5, 9), W('section', 5, 0, 7, 3), W('next', 5, 3, 3, 3), W('chord', 8, 3, 4, 3), W('tape', 5, 6, 4, 3), W('parts', 9, 6, 3, 3), W('overview', 0, 9, 12, 3)] },
    { id: 'conductor', name: 'Conductor', wide: [W('go', 0, 0, 4, 4), W('section', 4, 0, 4, 4), W('next', 8, 0, 4, 4), W('sections', 0, 4, 4, 8), W('songs', 4, 4, 4, 8), W('overview', 8, 4, 4, 2), W('chord', 8, 6, 4, 3), W('clock', 8, 9, 4, 3)] },
  ];
}

// ------------------------------------------------------------------ app state
const A = {
  ST: null, song: null, songKey: null, songs: [], setlist: Q.get('setlist') || store.get('setlist', null),
  who: Q.get('who') || store.get('who', null), viewId: Q.get('view') || store.get('view', null), edit: Q.get('edit') === '1', LAY: { schema: 1, performers: {} },
  settings: { theme: store.get('theme', 'coral'), bright: store.get('bright', 1), flash: store.get('flash', true), count: store.get('count', false), unlocked: store.get('unlocked', null) },
  demo: Q.get('demo') === '1', failures: 0, pickIdx: Q.has('idx') ? +Q.get('idx') : null, clock: { pos0: 0, t0: performance.now(), tempo: 100, playing: false }, queuedDemo: null,
  tiles: new Map(), selected: null, trayOpen: false, padOff: {}, lastSi: null, flashT: 0, demoLoops: [{ k: 1, state: 'empty' }, { k: 2, state: 'empty' }],
  soundsOpen: false, soundsData: null, soundsErr: '', demoSounds: [{ part: 'keys', name: 'Keys', active: 0, loaded: true, variants: [{ k: 0, label: 'Main sound', here: true }, { k: 1, label: 'Warm Pad', here: true }, { k: 2, label: 'Glass', here: true }] }],
};
const C = {                       // the context widgets read; refreshed every frame
  col: {}, settings: A.settings, act: {}, song: null, songs: [], padOff: A.padOff, set: null, toast: null, chordNotes: null,
  pos: 0, tempo: 100, bpb: 4, playing: false, si: -1, ni: -1, queued: false, cur: null, nxt: null, secBar: 0, secBars: 1, barsLeft: null, beat: 0, bar: 1,
  ci: -1, me: null, myParts: [], whoLine: '', go: null, canControl: false, songIdx: 0, edit: false, demo: false,
};

// ------------------------------------------------------------------ api
async function api(method, path, body) {
  const r = await fetch(path, { method, credentials: 'same-origin', headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.error || `HTTP ${r.status}`), { status: r.status });
  return j;
}
let toastT = 0;
function toast(msg, err = false) { const t = $('#toast'); t.textContent = msg; t.className = 'toast' + (err ? ' err' : ''); t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, err ? 5000 : 2200); }
C.toast = toast;

// ------------------------------------------------------------------ chords
const NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
const Q_IV = { '': [0, 4, 7], m: [0, 3, 7], 7: [0, 4, 7, 10], maj7: [0, 4, 7, 11], m7: [0, 3, 7, 10], sus4: [0, 5, 7], sus2: [0, 2, 7], dim: [0, 3, 6], m7b5: [0, 3, 6, 10], 6: [0, 4, 7, 9], m6: [0, 3, 7, 9], add9: [0, 2, 4, 7], 9: [0, 2, 4, 7, 10], m9: [0, 2, 3, 7, 10], maj9: [0, 2, 4, 7, 11], aug: [0, 4, 8], 5: [0, 7] };
C.chordNotes = (name) => {
  const m = /^([A-G])([b#]?)(.*?)(?:\/([A-G][b#]?))?$/.exec(name || ''); if (!m) return [];
  const base = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[m[1]] + (m[2] === '#' ? 1 : m[2] === 'b' ? -1 : 0), iv = Q_IV[m[3]]; if (!iv) return [];
  return iv.map((i) => NAMES[(base + i + 12) % 12]);
};

// ------------------------------------------------------------------ views & layouts
const performers = () => [{ id: 'conductor', name: 'Conductor', roles: [] }, ...(A.song?.performers || A.perfCache || [])];
const me = () => performers().find((p) => p.id === A.who) || null;
const isKeys = (p) => !!p && (p.roles.includes('keys') || (p.rigs || []).some((r) => r.kind === 'keys'));
const presetCache = {};   // presets get random widget ids: build them once per performer so tiles and layout agree until the first save
const presetsFor = (who) => (presetCache[who + isKeys(me())] = presetCache[who + isKeys(me())] || presets(who, isKeys(me())));
function views() {
  const saved = A.LAY.performers[A.who]?.views;
  return saved && saved.length ? saved : presetsFor(A.who);
}
function view() { const vs = views(); return vs.find((v) => v.id === A.viewId) || vs[0]; }
const colsNow = () => (A.gridW < 760 ? NARROW_COLS : WIDE_COLS);
function curLayout() { const v = view(); if (!v) return []; return colsNow() === NARROW_COLS ? (v.narrow || deriveNarrow(v.wide, MINS)) : v.wide; }
function setLayout(items) {
  const v = materialise(); if (!v) return;
  if (colsNow() === NARROW_COLS) v.narrow = items; else v.wide = items;
  scheduleSave();
}
/** First customisation: copy the presets into the saved doc so edits stick, and hand back the (saved) current view. */
function materialise() {
  const p = (A.LAY.performers[A.who] = A.LAY.performers[A.who] || {});
  if (!p.views || !p.views.length) p.views = JSON.parse(JSON.stringify(presetsFor(A.who)));
  return p.views.find((v) => v.id === A.viewId) || p.views[0];
}
let saveT = 0;
function scheduleSave() { clearTimeout(saveT); saveT = setTimeout(async () => { try { await api('PUT', '/api/stage/layouts', A.LAY); } catch (e) { toast('Couldn’t save the layout: ' + e.message, true); } }, 600); }

// ------------------------------------------------------------------ clock & context
const predict = (now) => { const k = A.clock; return k.playing ? k.pos0 + ((now - k.t0) / 1000) * (k.tempo / 60) : k.pos0; };

function syncFromServer() {
  const ST = A.ST, song = A.song; if (!ST || !song) return;
  const live = ST.live || {}, now = performance.now(), k = A.clock;
  if (!live.connected) return;                     // preview mode keeps its own clock
  const sc = live.playing ? ST.scene : null;
  let target = null;
  if (sc != null && song.sections[sc]) target = song.sections[sc].start + (live.offset != null ? live.offset : 0);
  const tempo = live.tempo || song.tempo || 100;
  if (target == null) { k.playing = false; k.tempo = tempo; if (live.playing === false && A.lastLivePlaying) k.pos0 = k.pos0; A.lastLivePlaying = false; return; }
  const was = k.playing, pred = predict(now), err = target - pred;
  if (!was || Math.abs(err) > 0.5) k.pos0 = target; else k.pos0 = pred + err * 0.25;
  k.t0 = now; k.tempo = tempo; k.playing = true; A.lastLivePlaying = true;
}

function demoTick(now) {
  const k = A.clock, song = A.song; if (!song) return;
  k.tempo = song.tempo || 100;
  const pos = predict(now);
  if (A.queuedDemo && k.playing && pos >= A.queuedDemo.at) { const q = A.queuedDemo; A.queuedDemo = null; if (q.i >= song.sections.length) { k.playing = false; k.pos0 = 0; } else { k.pos0 = song.sections[q.i].start; k.t0 = now; } }
  else if (k.playing && pos >= song.length) { k.pos0 = 0; k.t0 = now; }
}

const can = (k) => !A.acc || A.acc.host || (A.acc.perms || []).includes(k);
const isMember = () => !!A.acc && !A.acc.host && !!A.acc.who;      // opened their own join link: fixed to one performer
function computeCtx(now) {
  const song = A.song; C.song = song; C.edit = A.edit; C.songs = A.songs; C.songIdx = songIdx(); C.demo = isDemo();
  // joined by a personal link: what the host allowed this person decides (the server checks it again on every request)
  C.canControl = isMember() ? ['section', 'transport', 'song'].some(can) : (A.settings.unlocked ?? (A.who === 'conductor'));
  if (!song) return false;
  C.bpb = song.bpb; C.tempo = A.clock.tempo; C.playing = A.clock.playing;
  C.pos = clamp(predict(now), 0, song.length);
  const live = !isDemo(), ST = A.ST;
  const secs = song.sections, n = secs.length;
  let si = live && ST?.live?.playing && ST.scene != null && ST.scene < n ? ST.scene : secs.findIndex((s) => C.pos >= s.start && C.pos < s.end);
  if (!live && !A.clock.playing && A.clock.pos0 === 0) si = 0;
  C.si = si; C.cur = secs[si] || null;
  const fired = live ? ST?.fired : A.queuedDemo?.i;
  C.queued = fired != null && fired !== si; C.ni = C.queued ? fired : si + 1; C.nxt = secs[C.ni] || null;
  if (C.cur) {
    const into = C.pos - C.cur.start; C.secBars = (C.cur.end - C.cur.start) / song.bpb; C.secBar = clamp(Math.floor(into / song.bpb), 0, Math.max(0, Math.ceil(C.secBars) - 1));
    C.barsLeft = Math.max(0, Math.ceil((C.cur.end - C.pos) / song.bpb - 1e-6)); C.beat = Math.floor(((into % song.bpb) + song.bpb) % song.bpb);
    C.whoLine = C.cur.who.map((w) => `${w.who}: ${w.parts.join(', ')}`).join(' · ');
  } else { C.barsLeft = null; C.whoLine = ''; }
  C.bar = Math.floor(C.pos / song.bpb) + 1;
  let ci = -1; for (let i = 0; i < song.chords.length; i++) { if (song.chords[i].b <= C.pos + 1e-6) ci = i; else break; } C.ci = ci;
  C.me = me() && A.who !== 'conductor' ? me() : null;
  C.myParts = C.me ? song.parts.filter((p) => Object.values(p.live).some((v) => v.who === C.me.id)).map((part) => ({ part })) : [];
  C.go = live ? ST?.go : { action: 'fire', label: A.clock.playing ? 'Next section' : 'Start', sub: (secs[A.clock.playing ? C.ni : Math.max(si, 0)] || {}).name || '' };
  return true;
}
const isDemo = () => A.demo || !A.ST?.live?.connected;
function songIdx() { return A.ST?.loaded?.index ?? A.pickIdx ?? 0; }

// ------------------------------------------------------------------ actions
C.set = (k, v) => { A.settings[k] = v; store.set(k, v); paintBar(); };
const setlistBody = (o = {}) => ({ setlist: A.setlist, ...o });
C.act = {
  async fire(i) { if (isDemo()) { if (!A.clock.playing) { A.clock.pos0 = A.song.sections[Math.min(i, A.song.sections.length - 1)].start; A.clock.t0 = performance.now(); A.clock.playing = true; } else A.queuedDemo = { i, at: Math.ceil(predict(performance.now()) / A.song.bpb) * A.song.bpb }; return; } await run(() => api('POST', '/api/show/fire', setlistBody({ scene: i }))); },
  async go() {
    if (isDemo()) { if (!A.clock.playing) return C.act.fire(Math.max(C.si, 0)); return C.act.fire(C.ni); }
    await run(async () => { const r = await api('POST', '/api/show/go', setlistBody()); toast(r.action === 'fire' ? `→ ${r.label}` : r.action === 'open' ? (r.building ? `Building ${r.opening}… about a minute` : `Loading ${r.opening}…`) : '…'); });
  },
  async back() {
    if (isDemo()) return C.act.fire(Math.max(0, (C.queued ? C.ni : C.si) - 1));
    const n = A.song?.sections.length || 0, ST = A.ST; if (!ST?.loaded || !n) return;
    const base = ST.fired != null && ST.fired !== ST.scene ? ST.fired : (ST.live.playing ? ST.scene : null);
    await run(() => api('POST', '/api/show/fire', setlistBody({ scene: base == null ? 0 : Math.max(0, Math.min(base, n) - 1) })));
  },
  async stop() { if (isDemo()) { A.clock.playing = false; A.queuedDemo = null; return; } await run(() => api('POST', '/api/show/stop', {})); },
  async openSong(i) {
    if (isDemo()) { A.pickIdx = i; A.clock = { pos0: 0, t0: performance.now(), tempo: 100, playing: true }; A.queuedDemo = null; ensureSong(); return; }
    const x = A.songs[i]; if (!x) return; const playing = A.ST?.live?.playing && A.ST?.scene != null;
    if (playing && !confirm(`Live is playing. Switch to ${x.title} now?`)) return;
    await run(async () => { const r = await api('POST', '/api/show/open', setlistBody({ i, force: !!playing })); toast(r.opening ? (r.building ? `Building ${r.opening}… about a minute` : `Loading ${r.opening}…`) : r.started ? `→ ${r.started}` : `${r.selected}: press Go`); });
  },
  // Loop lanes (lls/loops.py). Preview mode has two pretend lanes so a layout can be tried at home (no quantize there).
  async loops() {
    if (isDemo()) return { lanes: A.demoLoops.map((l) => ({ k: l.k, state: l.state, queued: false })), source: 'preview' };
    return api('GET', '/api/stage/loops?' + loopQuery());
  },
  async loop(k, action) {
    if (isDemo()) {
      const l = A.demoLoops.find((x) => x.k === k); if (!l) return;
      l.state = action === 'clear' ? 'empty' : { empty: 'recording', recording: 'playing', playing: 'stopped', stopped: 'playing' }[l.state];
      return;
    }
    try { await api('POST', '/api/stage/loop', { ...Object.fromEntries(new URLSearchParams(loopQuery())), k, action }); } catch (e) { toast(e.message, true); }
  },
  // Sound alternates (lls/sounds.py): flip a live keys part between the sounds prepared for it. Preview mode has one pretend part.
  async sounds() {
    if (isDemo()) return { parts: A.demoSounds };
    return api('GET', '/api/stage/sounds?' + loopQuery());
  },
  async sound(part, k) {
    if (isDemo()) { const p = A.demoSounds.find((x) => x.part === part); if (p) p.active = k; return; }
    try { await api('POST', '/api/stage/sound', { ...Object.fromEntries(new URLSearchParams(loopQuery())), part, k }); } catch (e) { toast(e.message, true); }
  },
  async mute(ids, on) {
    if (isDemo()) return;
    try { for (const part of ids) await api('POST', '/api/stage/pad', { slug: A.song.slug, lineup: A.song.lineup, part, mute: on }); } catch (e) { toast(e.message, true); }
  },
};
function loopQuery() {
  const q = new URLSearchParams({ slug: A.song.slug, lineup: A.song.lineup, who: C.me.id });
  if (C.si >= 0) q.set('section', C.si);                       // which sound is live in this section (a shared keyboard)
  const li = A.ST?.loaded?.index; if (li != null) q.set('song_index', li);   // a whole-show set prefixes its tracks "NN "
  return q.toString();
}
let busy = false;
async function run(fn) { if (busy) return; busy = true; try { await fn(); } catch (e) { toast(e.message, true); } finally { busy = false; poll(true); } }

// ------------------------------------------------------------------ polling
let pollT = 0;
async function poll(now = false) {
  clearTimeout(pollT);
  try {
    A.ST = await api('GET', '/api/show/state' + (A.setlist ? '?setlist=' + encodeURIComponent(A.setlist) : ''));
    A.failures = 0;
    if (A.ST.setlist) { A.setlist = A.ST.setlist.slug; store.set('setlist', A.setlist); }
    A.songs = (A.ST.setlist?.songs || []);
    await ensureSong();
    syncFromServer();
  } catch (e) {
    A.failures++;
    if (e.status === 403) $('#status').textContent = e.message;
  }
  paintStatus();
  pollT = setTimeout(poll, document.hidden ? 2000 : 250);
}

async function ensureSong() {
  let slug, lineup;
  const idx = songIdx();
  const e = A.songs[idx] || A.songs[0];
  if (e) { slug = e.slug; lineup = Q.get('lineup') || e.lineup; }
  else {
    if (!A.allSongs) { try { A.allSongs = await api('GET', '/api/stage/songs'); } catch { A.allSongs = []; } }
    const s = A.allSongs.find((x) => x.slug === Q.get('song')) || A.allSongs[0]; if (s) { slug = s.slug; lineup = s.lineups[0] || 'default'; }
  }
  if (!slug) return;
  const key = slug + '|' + lineup; if (key === A.songKey) return;
  A.songKey = key;
  try {
    const song = await api('GET', `/api/stage/song?slug=${encodeURIComponent(slug)}&lineup=${encodeURIComponent(lineup)}`);
    A.song = song; A.perfCache = song.performers;
    if (!A.who) A.who = song.performers.find((p) => isKeys(p))?.id || 'conductor';
    if (!A.demoStarted) { A.demoStarted = true; const k = A.clock; k.pos0 = (song.sections[Math.min(3, song.sections.length - 1)]?.start || 0) + song.bpb * 2; k.t0 = performance.now(); k.playing = true; k.tempo = song.tempo || 100; }
    else if (isDemo()) { A.clock.pos0 = 0; A.clock.t0 = performance.now(); }
    rebuild(); paintBar();
  } catch (err) { A.songKey = null; toast(err.message, true); }
}

// ------------------------------------------------------------------ rendering: top bar
function pill(label, cls = '', attrs = '') { return `<button class="pill ${cls}" ${attrs}>${label}</button>`; }
function paintBar() {
  const v = view(), vs = views(), s = A.settings, m = me();
  const song = A.songs[songIdx()] || { title: A.song?.title || '—' };
  $('#bar').innerHTML = `
    <div class="grp">${isMember() ? pill(esc(m?.name || A.acc.name || '—'), 'who fixed', 'disabled title="You joined with your own link"') : pill(`${esc(m?.name || 'Pick')} ▾`, 'who', 'data-act="who"')}</div>
    <div class="grp views">${vs.map((x) => pill(esc(x.name), 'tab' + (x.id === v?.id ? ' on' : ''), `data-act="view" data-id="${esc(x.id)}"`)).join('')}${A.edit ? pill('＋', 'tab add', 'data-act="newview" title="New view"') : ''}</div>
    <div class="grp song">${pill('‹', 'sq', 'data-act="prev"')}${pill(`<span class="dm">${A.songs.length ? songIdx() + 1 + '/' + A.songs.length : 'SONG'}</span> ${esc(song.title)}`, 'songp', 'data-act="songs"')}${pill('›', 'sq', 'data-act="next"')}</div>
    <div class="grp right">
      ${pill('<i class="led"></i>FLASH', 'tg' + (s.flash ? ' on' : ''), 'data-act="flash"')}${pill('<i class="led"></i>COUNT', 'tg' + (s.count ? ' on' : ''), 'data-act="count"')}${isMember() ? '' : pill(`<i class="led"></i>${C.canControl ? 'LIVE' : 'LOCK'}`, 'tg' + (C.canControl ? ' on' : ''), 'data-act="lock" title="Lock/unlock section & song controls"')}
      <div class="knob" data-act="bright" title="Brightness (drag)"><i style="transform:rotate(${-135 + (s.bright - 0.25) / 0.75 * 270}deg)"></i><span class="dm">BRIGHT</span></div>
      ${can('instruments') ? pill('♪ SOUNDS', 'tg' + (A.soundsOpen ? ' on' : ''), 'data-act="sounds" title="Switch between your prepared sounds"') : ''}${pill('THEME ▾', '', 'data-act="theme"')}${can('layout') ? pill(A.edit ? 'DONE' : 'EDIT', 'edit' + (A.edit ? ' on' : ''), 'data-act="edit"') : ''}
    </div>`;
  paintEditBar();
}
function paintStatus() {
  const ST = A.ST, live = ST?.live || {}; let t = '';
  const chip = $('#mode');
  if (isDemo()) { chip.hidden = false; chip.innerHTML = `<b>PREVIEW</b> ${A.demo ? 'demo mode' : live.connected === false ? (live.error ? 'Live not connected' : 'Live not connected') : 'connecting…'} <button data-act="demoplay">${A.clock.playing ? '❚❚' : '▶'}</button>`; }
  else { chip.hidden = true; }
  if (A.failures >= 2) t = 'Can’t reach the laptop. Live keeps playing; use its scene buttons if needed.';
  else if (ST?.opening) t = `Loading ${ST.opening.title} in Live…`;
  $('#status').textContent = t;
  $('#conn').classList.toggle('on', !!live.connected);
}
function paintEditBar() {
  const eb = $('#editbar'); eb.hidden = !A.edit; $('#app').classList.toggle('editing', A.edit);
  if (!A.edit) return;
  const v = view(), narrow = colsNow() === NARROW_COLS;
  eb.innerHTML = `${pill('＋ Widget', A.trayOpen ? 'on' : '', 'data-act="tray"')}<input id="vname" value="${esc(v?.name || '')}" aria-label="View name" maxlength="24">
    ${pill('Duplicate', '', 'data-act="dupview"')}${pill('Delete view', '', 'data-act="delview"')}${pill('Reset to preset', '', 'data-act="reset"')}
    <span class="sp"></span><span class="hint dm">${narrow ? `PHONE LAYOUT · ${v?.narrow ? 'custom' : 'auto'}` : 'DRAG TO MOVE · DRAG EDGES & CORNERS TO RESIZE · ⚙ FOR SETTINGS'}</span>${narrow && v?.narrow ? pill('Reset phone layout', '', 'data-act="resetnarrow"') : ''}`;
  $('#vname').addEventListener('change', (e) => { const vv = materialise(); vv.name = e.target.value.trim() || vv.name; scheduleSave(); paintBar(); });
}

// ------------------------------------------------------------------ rendering: the grid
let cw = 100, rh = 60; const GAP = 8;
function geometry() {
  const wrap = $('#gridwrap'); A.gridW = wrap.clientWidth; const cols = colsNow();
  cw = (A.gridW - GAP * (cols + 1)) / cols;
  rh = cols === NARROW_COLS ? 64 : clamp((wrap.clientHeight - GAP * 13) / 12, 40, 100);
}
function applyPos(tile, r) { const p = cellPx(r, cw, rh, GAP); Object.assign(tile.style, { left: p.left + 'px', top: p.top + 'px', width: p.width + 'px', height: p.height + 'px' }); tile._r = r; }
function growGrid(items) { const rows = items.reduce((m, i) => Math.max(m, i.y + i.h), 0); $('#grid').style.height = (rows * (rh + GAP) + GAP + (A.trayOpen ? 130 : 0)) + 'px'; }

let mounted = [];
function rebuild() {
  geometry();
  mounted.forEach((m) => m.inst?.destroy?.()); mounted = []; A.tiles.clear();
  const grid = $('#grid'); grid.innerHTML = '';
  if (!A.song) return;
  const items = curLayout();
  const opts0 = (it) => ({ ...Object.fromEntries((WIDGETS[it.type]?.opts || []).map((o) => [o.k, o.def])), ...(it.opts || {}) });
  computeCtx(performance.now());
  for (const it of items) {
    const def = WIDGETS[it.type]; if (!def) continue;
    const tile = document.createElement('div'); tile.className = 'tile t-' + it.type; tile.dataset.id = it.id;
    tile.innerHTML = `<div class="body"></div><div class="chrome"><span class="ttl">${esc(def.name)}</span><button class="gear" title="Settings">⚙</button><button class="del" title="Remove">✕</button>
      ${['nw', 'ne', 'sw', 'se'].map((d) => `<i class="h c ${d}" data-d="${d}"></i>`).join('')}${['n', 's', 'e', 'w'].map((d) => `<i class="h e ${d}" data-d="${d}"></i>`).join('')}</div>`;
    grid.appendChild(tile); applyPos(tile, it); A.tiles.set(it.id, tile);
    let inst = null; try { inst = def.mount($('.body', tile), C, opts0(it)); } catch (e) { console.error(it.type, e); $('.body', tile).textContent = it.type + ': ' + e.message; }
    mounted.push({ id: it.id, inst });
  }
  growGrid(items); draw(performance.now());
}
function relayout(items, skipId) { items.forEach((it) => { const t = A.tiles.get(it.id); if (t && it.id !== skipId) applyPos(t, it); }); growGrid(items); }

// ------------------------------------------------------------------ the frame loop
let lastT = 0;
function draw(now) {
  if (isDemo()) demoTick(now);
  if (!computeCtx(now)) return;
  for (const m of mounted) { try { m.inst?.update(C); } catch (e) { /* a broken widget must not stop the others */ if (!m.err) { m.err = 1; console.error(e); } } }
  cues(now);
}
function frame(now) {   // the one animation loop (~30 fps)
  requestAnimationFrame(frame);
  if (now - lastT < 33) return; lastT = now; draw(now);
}
window.addEventListener('stage-redraw', () => draw(performance.now()));   // a canvas was just resized (that clears it): repaint now
function cues(now) {
  const s = A.settings, playing = C.playing;
  if (C.si !== A.lastSi) { if (A.lastSi != null && playing && s.flash && C.si >= 0) { const f = $('#flash'); f.classList.remove('go'); void f.offsetWidth; f.classList.add('go'); } A.lastSi = C.si; }
  const ct = $('#count'); const show = s.count && playing && C.barsLeft === 1 && C.nxt;
  if (show) { const n = Math.max(1, Math.ceil(C.bpb - C.beat - ((C.pos - (C.cur?.start || 0)) % 1))); const t = String(n); if (ct.textContent !== t) { ct.textContent = t; } }
  ct.classList.toggle('on', !!show);
}

// ------------------------------------------------------------------ Sounds sheet (built in, not a widget): switch a live keys part's sound
let soundsT = 0;
function toggleSounds(on = !A.soundsOpen) { A.soundsOpen = on; clearTimeout(soundsT); if (on) refreshSounds(); paintSounds(); paintBar(); }
async function refreshSounds() {
  clearTimeout(soundsT);
  if (!A.soundsOpen) return;
  try { A.soundsData = await C.act.sounds(); A.soundsErr = ''; } catch (e) { A.soundsErr = e.message; }
  paintSounds();
  soundsT = setTimeout(refreshSounds, 900);
}
function paintSounds() {
  const el = $('#sounds'); el.hidden = !A.soundsOpen; if (!A.soundsOpen) return;
  const parts = A.soundsData?.parts || [];
  const body = A.soundsErr ? `<p class="snmsg bad">${esc(A.soundsErr)}</p>`
    : !A.soundsData ? '<p class="snmsg">Asking Live…</p>'
    : !parts.length ? '<p class="snmsg">No extra sounds for you in this song. The host can add some in the app: Lineup → the ♪ button on your part, then rebuild the song.</p>'
    : parts.map((p) => `<section class="snp"><div class="snt"><b>${esc(p.name)}</b>${p.muted ? '<span class="dm bad">PART MUTED</span>' : ''}${p.loaded ? '' : '<span class="dm bad">NOT IN THE OPEN SET: load the song again</span>'}</div>
      <div class="snv">${p.variants.map((v) => `<button class="sn ${v.k === p.active ? 'on' : ''}" data-part="${esc(p.part)}" data-k="${v.k}" ${v.here ? '' : 'disabled'} aria-pressed="${v.k === p.active}"><i class="led"></i>${esc(v.label)}</button>`).join('')}</div></section>`).join('');
  el.innerHTML = `<div class="snh"><b class="dm">SOUNDS</b><span class="dm">${esc(C.me?.name || '')} · tap one to switch, it sounds on your next note</span><button class="pill sq" data-close aria-label="Close">✕</button></div>${body}`;
}
$('#sounds').addEventListener('click', async (e) => {
  if (e.target.closest('[data-close]')) return toggleSounds(false);
  const b = e.target.closest('.sn'); if (!b || b.disabled) return;
  const part = b.dataset.part, k = +b.dataset.k, p = A.soundsData?.parts?.find((x) => x.part === part);
  if (p) { p.active = k; paintSounds(); }                     // show it at once; the next poll confirms what Live says
  await C.act.sound(part, k); refreshSounds();
});

// ------------------------------------------------------------------ top bar actions
function menu(anchor, items, onPick, cls = '') {
  closeMenus();
  const m = document.createElement('div'); m.className = 'menu ' + cls;
  m.innerHTML = items.map((it, i) => it.sep ? '<hr>' : `<button data-i="${i}" class="${it.on ? 'on' : ''}">${it.html}</button>`).join('');
  document.body.appendChild(m);
  const r = anchor.getBoundingClientRect(); m.style.top = Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8) + 'px'; m.style.left = clamp(r.left, 8, innerWidth - m.offsetWidth - 8) + 'px';
  m.addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; closeMenus(); onPick(items[+b.dataset.i], +b.dataset.i); });
  setTimeout(() => document.addEventListener('pointerdown', outside, { once: true, capture: true }), 0);
  function outside(e) { if (!m.contains(e.target)) closeMenus(); else document.addEventListener('pointerdown', outside, { once: true, capture: true }); }
}
function closeMenus() { document.querySelectorAll('.menu,.pop').forEach((n) => n.remove()); }

$('#bar').addEventListener('click', (e) => {
  const b = e.target.closest('[data-act]'); if (!b) return; const a = b.dataset.act;
  if (a === 'who') menu(b, performers().map((p) => ({ id: p.id, on: p.id === A.who, html: `<b>${esc(p.name)}</b><small>${esc((p.roles || []).join(' · ') || 'whole band')}</small>` })), (it) => { A.who = it.id; store.set('who', A.who); A.viewId = null; A.settings.unlocked = null; store.set('unlocked', null); rebuild(); paintBar(); });
  else if (a === 'view') { A.viewId = b.dataset.id; store.set('view', A.viewId); rebuild(); paintBar(); }
  else if (a === 'newview') { const v = materialise(); const nv = { id: uid('v'), name: 'New view', wide: [W('section', 0, 0, 6, 4), W('next', 6, 0, 6, 4)] }; A.LAY.performers[A.who].views.push(nv); A.viewId = nv.id; scheduleSave(); rebuild(); paintBar(); }
  else if (a === 'prev') C.act.openSong(clamp(songIdx() - 1, 0, Math.max(0, A.songs.length - 1)));
  else if (a === 'next') C.act.openSong(clamp(songIdx() + 1, 0, Math.max(0, A.songs.length - 1)));
  else if (a === 'songs') menu(b, A.songs.map((s) => ({ i: s.i, on: s.i === songIdx(), html: `<b>${s.i + 1}. ${esc(s.title)}</b><small>${s.tempo ? Math.round(s.tempo) + ' BPM' : ''}${s.built ? '' : ' · not built'}</small>` })), (it) => C.act.openSong(it.i));
  else if (a === 'sounds') toggleSounds();
  else if (a === 'flash') C.set('flash', !A.settings.flash);
  else if (a === 'count') C.set('count', !A.settings.count);
  else if (a === 'lock') { C.set('unlocked', !C.canControl); }
  else if (a === 'theme') menu(b, Object.entries(THEMES).map(([k, t]) => ({ k, on: k === A.settings.theme, html: `<span class="sw">${t.swatch.map((c) => `<i style="background:${c}"></i>`).join('')}</span><b>${esc(t.name)}</b>` })), (it) => { A.settings.theme = it.k; store.set('theme', it.k); applyTheme(); paintBar(); }, 'themes');
  else if (a === 'edit') { A.edit = !A.edit; A.trayOpen = false; closeMenus(); paintBar(); rebuild(); }
});
$('#mode').addEventListener('click', (e) => { if (e.target.closest('[data-act="demoplay"]')) { const k = A.clock; k.pos0 = predict(performance.now()); k.t0 = performance.now(); k.playing = !k.playing; paintStatus(); } });
$('#editbar').addEventListener('click', (e) => {
  const b = e.target.closest('[data-act]'); if (!b) return; const a = b.dataset.act;
  if (a === 'tray') { A.trayOpen = !A.trayOpen; paintTray(); paintEditBar(); growGrid(curLayout()); }
  else if (a === 'dupview') { materialise(); const v = view(); const nv = { ...JSON.parse(JSON.stringify(v)), id: uid('v'), name: v.name + ' copy' }; A.LAY.performers[A.who].views.push(nv); A.viewId = nv.id; scheduleSave(); rebuild(); paintBar(); }
  else if (a === 'delview') { materialise(); const vs = A.LAY.performers[A.who].views; if (vs.length <= 1) return toast('Keep at least one view'); if (!confirm(`Delete the “${view().name}” view?`)) return; A.LAY.performers[A.who].views = vs.filter((x) => x.id !== view().id); A.viewId = null; scheduleSave(); rebuild(); paintBar(); }
  else if (a === 'reset') { if (!confirm(`Put ${me()?.name || 'this person'}’s views back to the presets? Your custom views are lost.`)) return; delete A.LAY.performers[A.who]; A.viewId = null; scheduleSave(); rebuild(); paintBar(); }
  else if (a === 'resetnarrow') { delete materialise().narrow; scheduleSave(); rebuild(); paintBar(); }
});
// brightness knob: drag up/down
{ let drag = null;
  $('#bar').addEventListener('pointerdown', (e) => { const k = e.target.closest('.knob'); if (!k) return; drag = { y: e.clientY, v: A.settings.bright }; try { k.setPointerCapture(e.pointerId); } catch { /* ignore */ } });
  $('#bar').addEventListener('pointermove', (e) => { if (!drag) return; A.settings.bright = clamp(drag.v + (drag.y - e.clientY) / 160, 0.25, 1); applyTheme(); const i = $('.knob i'); if (i) i.style.transform = `rotate(${-135 + (A.settings.bright - 0.25) / 0.75 * 270}deg)`; });
  $('#bar').addEventListener('pointerup', () => { if (drag) { store.set('bright', A.settings.bright); drag = null; } }); }

function applyTheme() {
  const t = THEMES[A.settings.theme] || THEMES.coral, r = document.documentElement.style;
  r.setProperty('--acc', t.acc); r.setProperty('--acc2', t.acc2); r.setProperty('--acc3', t.acc3);
  $('#screen').style.filter = `brightness(${A.settings.bright})`;
  const cs = getComputedStyle(document.documentElement);
  C.col = { acc: t.acc, acc2: t.acc2, acc3: t.acc3, ink: cs.getPropertyValue('--ink').trim() || '#f2f2f0', dim: cs.getPropertyValue('--dim').trim() || '#85858b', mono: cs.getPropertyValue('--mono').trim() || 'monospace' };
}

// ------------------------------------------------------------------ edit mode: tray, gear, drag, resize
function paintTray() {
  const t = $('#tray'); t.hidden = !(A.edit && A.trayOpen); if (t.hidden) return;
  t.innerHTML = `<div class="trh dm">ADD A WIDGET</div><div class="tri">${WIDGET_ORDER.map((k) => `<button data-add="${k}"><b>${esc(WIDGETS[k].name)}</b><small>${esc(WIDGETS[k].desc)}</small></button>`).join('')}</div>`;
}
$('#tray').addEventListener('click', (e) => {
  const b = e.target.closest('[data-add]'); if (!b) return; const k = b.dataset.add, d = WIDGETS[k], cols = colsNow(), items = curLayout();
  const w = Math.min(d.def.w, cols), spot = firstFree(items, w, d.def.h, cols);
  setLayout([...items, { id: uid(), type: k, x: spot.x, y: spot.y, w, h: d.def.h, opts: {} }]); rebuild();
  const wrap = $('#gridwrap'); wrap.scrollTo({ top: wrap.scrollHeight, behavior: 'smooth' });
});

const grid = $('#grid');
let drag = null;
grid.addEventListener('pointerdown', (e) => {
  if (!A.edit) return;
  const tile = e.target.closest('.tile'); if (!tile) return;
  if (e.target.closest('.del')) return; if (e.target.closest('.gear')) return;
  const id = tile.dataset.id, items = curLayout(), it = items.find((x) => x.id === id); if (!it) return;
  const hd = e.target.closest('.h');
  drag = { id, mode: hd ? 'resize' : 'move', dir: hd?.dataset.d, x0: e.clientX, y0: e.clientY, r0: { x: it.x, y: it.y, w: it.w, h: it.h }, items, tile, moved: false };
  try { tile.setPointerCapture(e.pointerId); } catch { /* pointer already gone */ } tile.classList.add('dragging'); selectTile(id);
  const g = document.createElement('div'); g.className = 'ghost'; grid.appendChild(g); drag.ghost = g; applyGhost(it);
  e.preventDefault();
});
grid.addEventListener('pointermove', (e) => {
  if (!drag) return;
  const dxp = e.clientX - drag.x0, dyp = e.clientY - drag.y0; if (Math.abs(dxp) + Math.abs(dyp) > 3) drag.moved = true;
  const cols = colsNow(), dx = Math.round(dxp / (cw + GAP)), dy = Math.round(dyp / (rh + GAP)), r0 = drag.r0, p0 = cellPx(r0, cw, rh, GAP);
  let r;
  if (drag.mode === 'move') {
    r = moveRect(r0, dx, dy, cols);
    Object.assign(drag.tile.style, { left: p0.left + dxp + 'px', top: p0.top + dyp + 'px' });
  } else {
    const d = drag.dir, mn = MINS[drag.items.find((x) => x.id === drag.id).type] || { w: 1, h: 1 };
    r = resizeRect(r0, d, dx, dy, cols, { w: Math.min(mn.w, cols), h: mn.h });
    const px = { left: p0.left, top: p0.top, width: p0.width, height: p0.height };
    if (d.includes('e')) px.width += dxp; if (d.includes('s')) px.height += dyp; if (d.includes('w')) { px.left += dxp; px.width -= dxp; } if (d.includes('n')) { px.top += dyp; px.height -= dyp; }
    Object.assign(drag.tile.style, { left: px.left + 'px', top: px.top + 'px', width: Math.max(40, px.width) + 'px', height: Math.max(30, px.height) + 'px' });
  }
  drag.r = r; drag.preview = resolve(drag.items.map((x) => (x.id === drag.id ? { ...x, ...r } : x)), drag.id, cols);
  relayout(drag.preview, drag.id); applyGhost(drag.preview.find((x) => x.id === drag.id));
});
const endDrag = (commit) => (e) => {
  if (!drag) return; const d = drag; drag = null;
  d.tile.classList.remove('dragging'); d.ghost.remove();
  if (commit && d.moved && d.preview) { setLayout(d.preview.map((x) => ({ ...d.items.find((y) => y.id === x.id), ...x }))); }
  rebuild(); if (A.selected) selectTile(A.selected);
};
grid.addEventListener('pointerup', endDrag(true)); grid.addEventListener('pointercancel', endDrag(false));
function applyGhost(r) { const p = cellPx(r, cw, rh, GAP); Object.assign(drag.ghost.style, { left: p.left + 'px', top: p.top + 'px', width: p.width + 'px', height: p.height + 'px' }); }
function selectTile(id) { A.selected = id; A.tiles.forEach((t, k) => t.classList.toggle('sel', k === id)); }

grid.addEventListener('click', (e) => {
  if (!A.edit) return;
  const tile = e.target.closest('.tile'); if (!tile) { closeMenus(); return; }
  const id = tile.dataset.id;
  if (e.target.closest('.del')) { setLayout(curLayout().filter((x) => x.id !== id)); closeMenus(); rebuild(); }
  else if (e.target.closest('.gear')) gearPop(tile, id);
});

function gearPop(tile, id) {
  closeMenus();
  const it = curLayout().find((x) => x.id === id), def = WIDGETS[it.type]; if (!it || !def) return;
  const cur = { ...Object.fromEntries(def.opts.map((o) => [o.k, o.def])), ...(it.opts || {}) };
  const p = document.createElement('div'); p.className = 'pop';
  const field = (o) => {
    const v = cur[o.k];
    if (o.type === 'select') return `<label>${esc(o.label)}<select data-k="${o.k}">${o.options.map(([val, lab]) => `<option value="${esc(val)}" ${String(v) === String(val) ? 'selected' : ''}>${esc(lab)}</option>`).join('')}</select></label>`;
    if (o.type === 'range') return `<label>${esc(o.label)} <b class="v">${v}</b><input type="range" data-k="${o.k}" min="${o.min}" max="${o.max}" step="${o.step}" value="${v}"></label>`;
    return `<label class="row"><span>${esc(o.label)}</span><input type="checkbox" data-k="${o.k}" ${v ? 'checked' : ''}></label>`;
  };
  p.innerHTML = `<h4>${esc(def.name)}</h4><p>${esc(def.desc)}</p>${def.opts.map(field).join('') || '<p class="dim">No settings: resize it and it adapts.</p>'}<div class="sz dm">${it.w} × ${it.h} cells</div>`;
  document.body.appendChild(p);
  const r = tile.getBoundingClientRect(); p.style.left = clamp(r.right - p.offsetWidth - 8, 8, innerWidth - p.offsetWidth - 8) + 'px'; p.style.top = clamp(r.top + 34, 8, innerHeight - p.offsetHeight - 8) + 'px';
  const apply = (e) => { const el = e.target.closest('[data-k]'); if (!el) return; const o = def.opts.find((x) => x.k === el.dataset.k); let val = el.type === 'checkbox' ? el.checked : el.type === 'range' ? +el.value : el.value; if (o.type === 'select' && typeof o.def === 'number') val = +val;
    const items = curLayout().map((x) => (x.id === id ? { ...x, opts: { ...(x.opts || {}), [o.k]: val } } : x)); setLayout(items); if (el.type === 'range') el.closest('label').querySelector('.v').textContent = val; };
  p.addEventListener('input', (e) => { if (e.target.type === 'range') apply(e); });
  p.addEventListener('change', (e) => { apply(e); if (e.target.type !== 'range') rebuild(); else rebuild(); });
  setTimeout(() => document.addEventListener('pointerdown', function o(e) { if (!p.contains(e.target)) p.remove(); else document.addEventListener('pointerdown', o, { once: true, capture: true }); }, { once: true, capture: true }), 0);
}

// ------------------------------------------------------------------ keyboard (same keys as the Show page; Bluetooth page-turner pedals send these)
document.addEventListener('keydown', (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey || e.target.closest('select, input, textarea') || A.edit) return;
  const guard = (f) => { e.preventDefault(); if (C.canControl) f(); else toast('Controls are locked: tap LOCK in the top bar'); };
  if ([' ', 'ArrowRight', 'ArrowDown', 'PageDown', 'Enter'].includes(e.key)) guard(() => C.act.go());
  else if (['ArrowLeft', 'ArrowUp', 'PageUp'].includes(e.key)) guard(() => C.act.back());
  else if (e.key === 'Escape' || e.key === '.') guard(() => C.act.stop());
});

// ------------------------------------------------------------------ boot
let rT = 0;
new ResizeObserver(() => {
  if (!A.song) return; const before = colsNow(); geometry();
  if (colsNow() !== before) { clearTimeout(rT); rT = setTimeout(() => { rebuild(); paintEditBar(); }, 80); } else relayout(curLayout());   // same columns: just reposition, no remount
}).observe($('#gridwrap'));
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
async function wake() { try { await navigator.wakeLock?.request('screen'); } catch { /* plain http */ } }
document.addEventListener('visibilitychange', () => { if (!document.hidden) wake(); }); wake();

(async function boot() {
  applyTheme();
  try { A.acc = await api('GET', '/api/stage/me'); } catch { A.acc = null; }
  if (isMember()) { A.who = A.acc.who; A.viewId = Q.get('view') || store.get('view', null); }
  try { A.LAY = await api('GET', '/api/stage/layouts'); } catch { /* new install: presets only */ }
  paintBar(); await poll(); applyTheme(); paintBar(); rebuild();
  requestAnimationFrame(frame);
})();
window.__stage = { A, C };
if (Q.has('debug')) setTimeout(() => { document.title = JSON.stringify({ gw: $('#gridwrap').clientWidth, gh: $('#gridwrap').clientHeight, cw, rh, cols: colsNow(), bar: $('#bar').offsetHeight, w: innerWidth, h: innerHeight }); }, 2500);   // for debugging in the console
