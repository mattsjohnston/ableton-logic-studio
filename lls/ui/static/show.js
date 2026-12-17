// Show page: a phone/iPad remote for a gig. Polls /api/show/state; Go/Back/Stop and taps call /api/show/*.
// Live runs the show; if this page or the laptop's UI server goes away, Live's own scene buttons still work.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem('show.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('show.' + k, JSON.stringify(v)); } catch { /* private mode */ } },
};

let ST = null, busy = false, pollT = 0, failures = 0;
let setlist = new URLSearchParams(location.search).get('setlist') || store.get('setlist', null);

async function api(method, path, body) {
  const r = await fetch('/api/show/' + path, {
    method, credentials: 'same-origin',
    headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.error || `HTTP ${r.status}`), { status: r.status });
  return j;
}

let toastT = 0;
function toast(msg, err = false) {
  const t = $('#toast'); t.textContent = msg; t.className = 'toast' + (err ? ' err' : ''); t.hidden = false;
  clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, err ? 5000 : 2200);
}

async function poll() {
  clearTimeout(pollT);
  try {
    ST = await api('GET', 'state' + (setlist ? '?setlist=' + encodeURIComponent(setlist) : ''));
    failures = 0;
    if (ST.setlist) { setlist = ST.setlist.slug; store.set('setlist', setlist); }
    render();
  } catch (e) {
    failures++;
    if (failures === 2) { ST = null; render(); }
    $('#status').textContent = e.status === 403 ? e.message : 'Can’t reach the laptop. Live keeps playing; use its scene buttons if needed.';
  }
  pollT = setTimeout(poll, document.hidden ? 2000 : 400);
}

function render() {
  const live = ST?.live || {}, sl = ST?.setlist, loaded = ST?.loaded, secs = ST?.sections || [];
  $('#conn').classList.toggle('on', !!live.connected);
  $('#conn').title = live.connected ? `Live connected · ${Math.round(live.tempo || 0)} BPM` : (live.error || 'Live not connected');

  // setlist picker
  const sel = $('#setlist');
  const opts = (ST?.setlists || []).map((x) => `<option value="${esc(x.slug)}">${esc(x.name)} (${x.songs})</option>`).join('');
  if (sel.dataset.h !== opts) { sel.innerHTML = opts || '<option>No setlists yet</option>'; sel.dataset.h = opts; }
  if (sl) sel.value = sl.slug;

  // now playing
  const n = secs.length, sc = live.playing ? ST.scene : null, fired = ST.fired;   // per song (one file can hold several)
  const idx = loaded?.index;
  $('#song-pos').textContent = loaded && idx != null && sl ? `${idx + 1}/${sl.songs.length}` : '';
  $('#song-title').textContent = loaded ? loaded.title : (live.connected ? 'No song open' : 'Live not connected');
  $('#song-meta').textContent = loaded ? `${Math.round(live.tempo || 0)} BPM${loaded.lineup ? ' · ' + loaded.lineup : ''}${loaded.songs_in_file > 1 ? ` · file ${loaded.file + 1} (${loaded.songs_in_file} songs)` : ''}` : '';
  const cur = sc != null && sc < n ? secs[sc] : null;
  $('#sec-lbl').textContent = cur ? 'Now' : 'Section';
  $('#sec-name').textContent = cur ? cur.name + (cur.vamp ? ' ∞' : '') : (live.playing ? '—' : 'Stopped');
  $('#sec-who').textContent = cur ? whoLine(cur) : '';
  const bl = ST?.bars_left;
  $('#bars-left').textContent = cur && bl != null ? bl : '–';
  $('#bars-left').classList.toggle('soon', cur != null && bl != null && bl <= 2);
  const q = fired != null && fired !== sc ? fired : null;
  const nxt = q != null ? (q >= n ? 'STOP' : secs[q]?.name) : (cur ? (sc + 1 < n ? secs[sc + 1].name : 'end of song') : null);
  $('#next-line').innerHTML = nxt ? `${q != null ? 'Queued' : 'Next'}: <b>${esc(nxt)}</b>` : '';
  let status = '';
  if (ST?.opening) status = ST.opening.building ? `Building ${ST.opening.title}… about a minute, then it opens in Live` : `Loading ${ST.opening.title} in Live… (if Live asks to save, click Don’t Save)`;
  else if (live.busy) status = live.error;
  else if (!live.connected) status = 'Open Live (with AbletonOSC as a Control Surface).';
  else if (loaded && idx == null && sl) status = 'This song isn’t in the selected setlist.';
  else if (ST?.ended) status = 'Song finished.';
  else if (live.connected && !loaded) status = ST?.foreign ? `Live has ${ST.foreign} open on its own: Go loads the setlist’s first song.` : 'The set open in Live isn’t from this setlist: Go loads its first song.';
  $('#status').textContent = status;

  // buttons
  const go = ST?.go || { action: 'none', label: 'Go', sub: '' };
  $('#go-label').textContent = go.label; $('#go-sub').textContent = go.sub || '';
  $('#go').disabled = go.action === 'none';
  $('#go').classList.toggle('open', go.action === 'open');
  $('#go').classList.toggle('stopc', go.action === 'fire' && go.label === 'End song');
  $('#back').disabled = !loaded || !live.connected || !!ST?.opening;
  $('#stop').disabled = !live.connected;

  // sections
  const rows = secs.map((s) => `<li data-scene="${s.i}" class="${s.i === sc ? 'cur' : ''} ${s.i === q ? 'q' : ''}">
      <span class="n">${esc(s.name)}${s.vamp ? ' ∞' : ''}</span><span class="m">bar ${s.bar} · ${fmtBars(s.bars)}</span>
      ${s.who.length || s.cue ? `<span class="w">${esc(whoLine(s))}${s.cue && s.cue !== s.name ? ` · cue “${esc(s.cue)}”` : ''}</span>` : ''}</li>`);
  if (n) rows.push(`<li data-scene="${n}" class="stopr ${q === n ? 'q' : ''}"><span class="n">■ STOP</span><span class="m">ends the song</span></li>`);
  const sh = rows.join('') || '<li class="dim"><span class="n">Open a song from the setlist below</span></li>';
  if ($('#sections').dataset.h !== sh) { $('#sections').innerHTML = sh; $('#sections').dataset.h = sh; }

  // songs
  const songs = (sl?.songs || []).map((x) => `<li data-i="${x.i}" class="${idx === x.i ? 'cur' : ''} ${ST?.opening?.i === x.i ? 'loading' : ''} ${x.built ? '' : 'dim'}">
      <span class="n">${x.i + 1}. ${esc(x.title)}</span><span class="m">${x.tempo ? Math.round(x.tempo) + ' BPM' : ''}${x.built ? '' : ' · not built'}</span>
      ${x.notes ? `<span class="w">${esc(x.notes)}</span>` : ''}</li>`).join('');
  const so = songs || '<li class="dim"><span class="n">Make a setlist on the laptop (Setlists tab), then Build show</span></li>';
  if ($('#songs').dataset.h !== so) { $('#songs').innerHTML = so; $('#songs').dataset.h = so; }
  const ro = $('#ro');
  if (sl) ro.href = `/api/setlists/${encodeURIComponent(sl.slug)}/running-order`;
  ro.hidden = !sl?.built || !ST?.remote;   // the running order is served by the main UI only (laptop)

  $('#phones').hidden = !ST?.remote;
}

const whoLine = (s) => s.who.map((w) => `${w.who}: ${w.parts.join(', ')}`).join(' · ') || (s.who ? 'all backing' : '');
const fmtBars = (b) => `${+b.toFixed(2)} bar${b === 1 ? '' : 's'}`;

async function act(fn) {
  if (busy) return; busy = true;
  try { await fn(); } catch (e) { toast(e.message, true); } finally { busy = false; poll(); }
}

function goPress() {
  if (!ST?.go || ST.go.action === 'none') return;
  act(async () => {
    const r = await api('POST', 'go', { setlist });
    if (r.action === 'fire') toast(`→ ${r.label}`);
    else if (r.action === 'open') toast(r.building ? `Building ${r.opening}… about a minute` : `Loading ${r.opening}…`);
  });
}

function backPress() {
  const live = ST?.live || {}, n = ST?.sections?.length || 0;
  if (!ST?.loaded || !n) return;
  const base = ST.fired != null && ST.fired !== ST.scene ? ST.fired : (live.playing ? ST.scene : null);
  const target = base == null ? 0 : Math.max(0, Math.min(base, n) - 1);
  act(async () => { const r = await api('POST', 'fire', { setlist, scene: target }); toast(`← ${r.label}`); });
}

function stopPress() { act(async () => { await api('POST', 'stop', {}); toast('Stopped'); }); }

function openSong(i) {
  const x = ST?.setlist?.songs?.[i]; if (!x) return;
  const playing = ST?.live?.playing && ST?.scene != null;
  const here = ST?.loaded && x.file != null && x.file === ST.loaded.file;   // same Live file: no loading
  const done = (r) => toast(r.opening ? (r.building ? `Building ${r.opening}… about a minute` : `Loading ${r.opening}…`) : r.started ? `→ ${r.started}` : `${r.selected}: press Go to start`);
  if (here && !playing) { act(async () => done(await api('POST', 'open', { setlist, i }))); return; }
  confirmBox(playing ? 'Live is playing' : `Open ${x.title}?`,
    playing ? (here ? `Jump to ${x.title} now? It starts at the next bar, no gap.` : `Switch to ${x.title} now? The current song stops and there’s a short gap while Live loads.`)
      : `Loads it in Live. If Live asks to save the current set, click Don’t Save.`,
    playing ? 'Switch now' : 'Open',
    () => act(async () => done(await api('POST', 'open', { setlist, i, force: playing }))));
}

function confirmBox(title, text, ok, onOk) {
  const d = $('#dlg');
  d.innerHTML = `<h3>${esc(title)}</h3><p>${esc(text)}</p><div class="btns"><button data-v="no">Cancel</button><button class="pri" data-v="ok">${esc(ok)}</button></div>`;
  d.onclick = (e) => { const v = e.target.closest('button')?.dataset.v; if (!v) return; d.close(); if (v === 'ok') onOk(); };
  d.showModal();
}

// ---- phones (laptop only): LAN listener + link ----
async function phonesBox() {
  const r = ST?.remote; if (!r) return;
  const d = $('#dlg');
  const body = r.on
    ? `<p>On a phone or iPad on the <b>same Wi-Fi</b>, open:</p>${r.urls.map((u) => `<code>${esc(u)}</code>`).join('') || '<p>No network address found: is Wi-Fi on?</p>'}
       <p><b>Stage Deck</b> (each musician’s own screen):</p>${(r.stage_urls || []).map((u) => `<code>${esc(u)}</code>`).join('')}
       <p>The link includes this Mac’s key, so only people you give it to can control the show. The first time, macOS may ask whether Python can accept incoming connections: click Allow.</p>`
    : `<p>Let phones and iPads on the same Wi-Fi open this page. They can only see and control the show: no editing, nothing else on this Mac.</p>`;
  d.innerHTML = `<h3>Phones &amp; iPads</h3>${body}<div class="btns">${r.on ? '<button data-v="off">Turn off</button>' : ''}<button data-v="close">Close</button>${r.on ? '' : '<button class="pri" data-v="on">Turn on</button>'}</div>`;
  d.onclick = async (e) => {
    const v = e.target.closest('button')?.dataset.v; if (!v) return;
    if (v === 'close') { d.close(); return; }
    try { ST.remote = await api('POST', 'remote', { on: v === 'on', setlist }); d.close(); phonesBox(); } catch (err) { toast(err.message, true); d.close(); }
  };
  if (!d.open) d.showModal();
}

// ---- MIDI pedal (browsers with Web MIDI: Chrome/Edge on the laptop) ----
let midiMap = store.get('midi', {}), learning = null;
const midiKey = (d) => { const t = d[0] & 0xf0, ch = d[0] & 0x0f; return t === 0x90 || t === 0x80 ? `n${ch}:${d[1]}` : t === 0xb0 ? `c${ch}:${d[1]}` : t === 0xc0 ? `p${ch}:${d[1]}` : null; };
function onMidi(ev) {
  const d = ev.data, t = d[0] & 0xf0;
  const pressed = (t === 0x90 && d[2] > 0) || (t === 0xb0 && d[2] >= 64) || t === 0xc0;
  if (!pressed) return;
  const k = midiKey(d); if (!k) return;
  if (learning) { midiMap[learning] = k; store.set('midi', midiMap); toast(`${learning} = ${k}`); learning = null; pedalBox(); return; }
  if (midiMap.go === k) goPress(); else if (midiMap.back === k) backPress(); else if (midiMap.stop === k) stopPress();
}
let midiOn = false;
async function midiInit() {
  if (midiOn || !navigator.requestMIDIAccess) return !!midiOn;
  try {
    const m = await navigator.requestMIDIAccess();
    const hook = () => { for (const i of m.inputs.values()) i.onmidimessage = onMidi; };
    hook(); m.onstatechange = hook; midiOn = true;
  } catch { midiOn = false; }
  return midiOn;
}
async function pedalBox() {
  const d = $('#dlg'), hasMidi = await midiInit();
  const row = (k, l) => `<p><b>${l}</b>: ${midiMap[k] ? esc(midiMap[k]) : 'not set'} <button data-learn="${k}">${learning === k ? 'Press it now…' : 'Learn'}</button>${midiMap[k] ? ` <button data-clear="${k}">Clear</button>` : ''}</p>`;
  d.innerHTML = `<h3>Pedal</h3>
    <p><b>Bluetooth page-turner pedals</b> (AirTurn, PageFlip…) work on any phone or iPad: pair it, open this page, and it sends the keys below. Right/Down/Space = Go, Left/Up = Back.</p>
    ${hasMidi ? `<p><b>MIDI pedal or pad</b> on this computer: press Learn, then the pedal.</p>${row('go', 'Go')}${row('back', 'Back')}${row('stop', 'Stop')}`
      : '<p>MIDI pedals work in Chrome on the laptop (this browser has no Web MIDI).</p>'}
    <div class="btns"><button data-v="close">Done</button></div>`;
  d.onclick = (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.learn) { learning = b.dataset.learn; pedalBox(); return; }
    if (b.dataset.clear) { delete midiMap[b.dataset.clear]; store.set('midi', midiMap); pedalBox(); return; }
    learning = null; d.close();
  };
  if (!d.open) d.showModal();
}

// ---- wiring ----
$('#go').addEventListener('click', goPress);
$('#back').addEventListener('click', backPress);
$('#stop').addEventListener('click', stopPress);
$('#phones').addEventListener('click', phonesBox);
$('#pedal').addEventListener('click', pedalBox);
$('#setlist').addEventListener('change', (e) => { setlist = e.target.value; store.set('setlist', setlist); poll(); });
$('#sections').addEventListener('click', (e) => {
  const li = e.target.closest('li[data-scene]'); if (!li || !ST?.loaded) return;
  const s = +li.dataset.scene;
  act(async () => { const r = await api('POST', 'fire', { setlist, scene: s }); toast(`→ ${r.label}`); });
});
$('#songs').addEventListener('click', (e) => { const li = e.target.closest('li[data-i]'); if (li) openSong(+li.dataset.i); });
document.addEventListener('keydown', (e) => {
  if ($('#dlg').open || e.metaKey || e.ctrlKey || e.altKey || e.target.closest('select, input')) return;
  if ([' ', 'ArrowRight', 'ArrowDown', 'PageDown', 'Enter'].includes(e.key)) { e.preventDefault(); goPress(); }
  else if (['ArrowLeft', 'ArrowUp', 'PageUp'].includes(e.key)) { e.preventDefault(); backPress(); }
  else if (e.key === 'Escape' || e.key === '.') { e.preventDefault(); stopPress(); }
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
// keep the screen awake where allowed (secure contexts: the laptop's localhost page; phones: set Auto-Lock off)
async function wake() { try { await navigator.wakeLock?.request('screen'); } catch { /* not allowed over plain http */ } }
document.addEventListener('visibilitychange', () => { if (!document.hidden) wake(); });
wake();
if (store.get('midi', null)) midiInit();
poll();
