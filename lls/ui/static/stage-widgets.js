// Stage Deck widgets. Each: {name, desc, def:{w,h}, min:{w,h}, opts:[settings schema], mount(host, C, opts) -> {update(C), destroy?()}}.
// C is the shared context the app refreshes every frame (position, section, chord, who you are, actions); see stage.js.
// Widgets adapt to their size: text widgets with CSS container queries (stage.css), canvas/SVG widgets by measuring themselves.
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const setText = (n, t) => { if (n && n.textContent !== t) n.textContent = t; };
const toggle = (n, cls, on) => { if (n && n.classList.contains(cls) !== !!on) n.classList.toggle(cls, !!on); };
const fmtT = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const ROLE_NAMES = { drums: 'Drums', bass: 'Bass', pad: 'Pads', lead: 'Lead', keys: 'Keys', fx: 'FX', vocal: 'Vocals', audio: 'Audio' };

function watch(host, cb) {
  const ro = new ResizeObserver(() => cb(host.clientWidth, host.clientHeight));
  ro.observe(host); cb(host.clientWidth, host.clientHeight);
  return () => ro.disconnect();
}

function canvasIn(host) {
  const c = document.createElement('canvas'); c.className = 'cv'; host.appendChild(c);
  const o = { c, g: c.getContext('2d'), w: 0, h: 0, dpr: 1, onsize: null };
  const stop = watch(host, (w, h) => {
    o.dpr = Math.min(2, window.devicePixelRatio || 1); o.w = w; o.h = h;
    c.width = Math.max(1, Math.round(w * o.dpr)); c.height = Math.max(1, Math.round(h * o.dpr));
    c.style.width = w + 'px'; c.style.height = h + 'px'; o.g.setTransform(o.dpr, 0, 0, o.dpr, 0, 0);
    o.onsize?.(); window.dispatchEvent(new Event('stage-redraw'));
  });
  o.destroy = stop;
  return o;
}

const rr = (g, x, y, w, h, r) => { r = Math.min(r, w / 2, h / 2); g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r); g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath(); };
const alpha = (hex, a) => { const m = /^#?([0-9a-f]{6})$/i.exec(hex || ''); if (!m) return hex; const n = parseInt(m[1], 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };

// deterministic 0..1 noise so a waveform built from per-bar activity still looks like audio (and doesn't shimmer)
const noise = (i) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };

/** Loudness samples for the song, 4 per bar: the real mix when the server has one, else faked from part activity. */
function waveOf(song) {
  if (song._wave) return song._wave;
  const nb = Math.ceil(song.length / song.bpb), out = [];
  if (song.wave && song.wave.length) { song._wave = song.wave; return song._wave; }
  for (let b = 0; b < nb; b++) {
    const acts = song.parts.map((p) => p.bars?.[b]).filter((v) => v != null);
    const base = acts.length ? Math.min(1, acts.reduce((a, v) => a + v, 0) / Math.max(3, acts.length * 0.55)) : 0.3;
    for (let k = 0; k < 4; k++) out.push(clamp(base * (0.62 + 0.38 * noise(b * 4 + k)) + (base > 0.05 ? 0.04 : 0), 0, 1));
  }
  return (song._wave = out);
}

const secColor = (C, s) => (/chorus|hook/i.test(s.name) ? C.col.acc : /verse/i.test(s.name) ? C.col.acc2 : C.col.acc3);

function myLanes(C, o) {
  const ps = C.song.parts;
  if (o.lanes === 'all') return ps.filter((p) => p.bars).slice(0, 6);
  const mine = C.myParts.map((m) => m.part).filter((p) => p.bars);
  if (mine.length) return mine.slice(0, 6);
  return ps.filter((p) => p.bars && p.role !== 'fx').slice(0, 3);
}

export const WIDGETS = {};

// ---------------------------------------------------------------- section
WIDGETS.section = {
  name: 'Section', desc: 'Where you are: the section name, bar and beat.', def: { w: 4, h: 3 }, min: { w: 2, h: 1 }, opts: [],
  mount(host, C) {
    host.innerHTML = `<div class="w-sec"><div class="lbl dm">SECTION</div><div class="nm"></div><div class="mt"><span class="b"></span><span class="who"></span></div><div class="beats"></div></div>`;
    const nm = host.querySelector('.nm'), b = host.querySelector('.b'), who = host.querySelector('.who'), bt = host.querySelector('.beats');
    const nb = Math.max(1, Math.round(C.bpb));
    bt.innerHTML = '<i></i>'.repeat(nb);
    let W = 0, H = 0, last = '';
    const fit = () => { const t = nm.textContent || 'x'; nm.style.fontSize = clamp(Math.min(H * 0.4, (W - 28) / (t.length * 0.5)), 16, 150) + 'px'; };
    const stop = watch(host, (w, h) => { W = w; H = h; fit(); });
    return {
      update(C) {
        const t = C.cur ? C.cur.name + (C.cur.vamp ? ' ∞' : '') : (C.playing ? '—' : 'Stopped');
        if (t !== last) { last = t; nm.textContent = t; fit(); }
        setText(b, C.cur ? `BAR ${C.secBar + 1} / ${Math.max(1, Math.round(C.secBars))}` : '');
        setText(who, C.cur && !C.myParts.length ? C.whoLine : '');
        [...bt.children].forEach((n, i) => toggle(n, 'on', C.playing && i === C.beat));
      }, destroy: stop,
    };
  },
};

// ---------------------------------------------------------------- next cue
WIDGETS.next = {
  name: 'Next cue', desc: 'What section is coming and how many bars away. Small = one line.', def: { w: 3, h: 3 }, min: { w: 2, h: 1 }, opts: [],
  mount(host, C) {
    host.innerHTML = `<div class="w-next"><div class="lbl dm">NEXT</div><div class="nm"></div><div class="cd"></div><div class="dial"><i>4</i><i>3</i><i>2</i><i>1</i></div></div>`;
    const nm = host.querySelector('.nm'), cd = host.querySelector('.cd'), root = host.firstChild, boxes = [...host.querySelectorAll('.dial i')];
    const lbl = host.querySelector('.lbl');
    let W = 0, H = 0, last = '';
    const fit = () => { const t = nm.textContent || 'x'; nm.style.fontSize = clamp(Math.min(H * 0.22, (W - 24) / (t.length * 0.52)), 13, 64) + 'px'; };
    const stop = watch(host, (w, h) => { W = w; H = h; fit(); });
    return {
      update(C) {
        const t = C.nxt ? C.nxt.name : (C.cur ? 'End of song' : '—');
        if (t !== last) { last = t; nm.textContent = t; fit(); }
        setText(lbl, C.queued ? 'QUEUED' : 'NEXT');
        const bl = C.cur ? C.barsLeft : null;
        setText(cd, bl == null ? '–' : String(bl).padStart(2, '0'));
        toggle(root, 'soon', bl != null && bl <= 2); toggle(root, 'now', C.playing && bl === 1);
        boxes.forEach((n, i) => toggle(n, 'on', bl === 4 - i));
      }, destroy: stop,
    };
  },
};

// ---------------------------------------------------------------- chord
WIDGETS.chord = {
  name: 'Chords', desc: 'Current chord and the ones coming. Tiny = just "Em7 → G".', def: { w: 5, h: 3 }, min: { w: 2, h: 1 },
  opts: [{ k: 'ahead', label: 'Chords ahead', type: 'range', min: 1, max: 6, step: 1, def: 4 }],
  mount(host, C, o) {
    host.innerHTML = `<div class="w-chord"><div class="lbl dm">CHORD<span class="src"></span></div><div class="cur"></div><div class="notes"></div><div class="tiles"></div><div class="mini"></div></div>`;
    const cur = host.querySelector('.cur'), notes = host.querySelector('.notes'), tiles = host.querySelector('.tiles'), mini = host.querySelector('.mini');
    setText(host.querySelector('.src'), C.song.chord_src === 'midi' ? ' ~ from MIDI' : C.song.chord_src === 'none' ? ' · none' : '');
    let lastI = -2, W = 0, H = 0;
    const fit = () => { const t = cur.textContent || 'x'; cur.style.fontSize = clamp(Math.min(H * 0.34, (W * 0.5) / (t.length * 0.55)), 18, 120) + 'px'; };
    const stop = watch(host, (w, h) => { W = w; H = h; fit(); });
    const ahead = o.ahead || 4;
    return {
      update(C) {
        const ch = C.song.chords, i = C.ci;
        if (i !== lastI) {
          lastI = i;
          const name = i >= 0 ? ch[i].name : '—';
          cur.textContent = name; fit();
          notes.textContent = i >= 0 ? (C.chordNotes(name) || []).join('  ') : '';
          const up = ch.slice(i + 1, i + 1 + ahead);
          mini.textContent = up.length ? '→ ' + up[0].name : '';
          tiles.innerHTML = up.map((c, k) => `<div class="t" data-k="${k}"><b>${esc(c.name)}</b><small></small></div>`).join('');
        }
        [...tiles.children].forEach((t, k) => {
          const c = ch[i + 1 + k]; if (!c) return;
          const bars = (c.b - C.pos) / C.bpb;
          setText(t.lastChild, bars < 0.1 ? 'now' : bars < 1 ? '<1 bar' : `${Math.round(bars * 10) / 10} bars`.replace('.0 ', ' '));
        });
      }, destroy: stop,
    };
  },
};

// ---------------------------------------------------------------- song overview (waveform + sliding window)
WIDGETS.overview = {
  name: 'Song overview', desc: 'The whole song as a waveform with a window that slides along.', def: { w: 12, h: 2 }, min: { w: 3, h: 1 },
  opts: [{ k: 'window', label: 'Window (bars)', type: 'range', min: 2, max: 32, step: 1, def: 8 }, { k: 'tap', label: 'Tap a section to jump', type: 'toggle', def: false }],
  mount(host, C, o) {
    host.innerHTML = '<div class="w-ov"></div>'; const box = host.firstChild;
    const cv = canvasIn(box); const song = C.song, wave = waveOf(song), L = song.length, win = (o.window || 8) * song.bpb;
    let base = null;
    const pad = 8;
    const clip = (g, t, w) => { while (t.length > 2 && g.measureText(t).width > w) t = t.slice(0, -2) + '…'; return t; };
    const drawBase = () => {
      const { w, h, g } = cv; base = document.createElement('canvas'); base.width = cv.c.width; base.height = cv.c.height;
      const b = base.getContext('2d'); b.setTransform(cv.dpr, 0, 0, cv.dpr, 0, 0);
      const labelH = h > 70 ? 16 : 0, top = 6, bot = h - labelH - 4, mid = (top + bot) / 2, amp = (bot - top) / 2, W = w - pad * 2;
      song.sections.forEach((s) => { b.fillStyle = alpha(secColor(C, s), 0.1); b.fillRect(pad + s.start / L * W, top - 2, (s.end - s.start) / L * W, bot - top + 4); b.fillStyle = alpha('#ffffff', 0.14); b.fillRect(pad + s.start / L * W, top - 2, 1, bot - top + 4); });
      const n = wave.length, bw = Math.max(1, W / n);
      for (let i = 0; i < n; i++) { const v = Math.max(0.03, wave[i]); b.fillStyle = C.col.dim; b.fillRect(pad + i / n * W, mid - v * amp, Math.max(1, bw * 0.7), v * amp * 2); }
      if (labelH) { b.font = `11px ${C.col.mono}`; b.fillStyle = C.col.dim; b.textBaseline = 'alphabetic';
        song.sections.forEach((s, i) => { const x = pad + s.start / L * W + 4, sw = (s.end - s.start) / L * W - 6; if (sw > 34 && !(i && song.sections[i - 1].name.replace(/ \(cont\.\)/, '') === s.name.replace(/ \(cont\.\)/, '') && /cont/.test(s.name))) b.fillText(clip(b, s.name.toUpperCase(), sw), x, h - 4); }); }
      cv._m = { top, bot, mid, amp, W, labelH };
    };
    cv.onsize = drawBase; if (cv.w) drawBase();   // the canvas may already have its size by now
    const onTap = (e) => {
      if (!o.tap || !C.canControl) return;
      const r = box.getBoundingClientRect(), beat = (e.clientX - r.left - pad) / (r.width - pad * 2) * L;
      const i = song.sections.findIndex((s) => beat >= s.start && beat < s.end); if (i >= 0) C.act.fire(i);
    };
    box.addEventListener('click', onTap);
    return {
      update(C) {
        const { g, w, h } = cv; if (!base || !cv._m) return;
        const m = cv._m; g.clearRect(0, 0, w, h); g.drawImage(base, 0, 0, w, h);
        const W = m.W, x = pad + clamp(C.pos, 0, L) / L * W;
        g.save(); g.beginPath(); g.rect(pad, 0, x - pad, h - m.labelH); g.clip();
        const n = wave.length, bw = Math.max(1, W / n); g.fillStyle = C.col.ink;
        for (let i = 0; i < n; i++) { const v = Math.max(0.03, wave[i]); g.fillRect(pad + i / n * W, m.mid - v * m.amp, Math.max(1, bw * 0.7), v * m.amp * 2); }
        g.restore();
        const wx0 = pad + clamp(C.pos - win * 0.15, 0, L) / L * W, wx1 = pad + clamp(C.pos + win * 0.85, 0, L) / L * W;
        g.strokeStyle = C.col.acc; g.lineWidth = 1.5; rr(g, wx0, m.top - 4, Math.max(6, wx1 - wx0), m.bot - m.top + 8, 5); g.stroke();
        g.fillStyle = alpha(C.col.acc, 0.12); g.fill();
        g.fillStyle = '#fff'; g.fillRect(x - 1, m.top - 5, 2, m.bot - m.top + 10);
      }, destroy() { cv.destroy(); box.removeEventListener('click', onTap); },
    };
  },
};

// ---------------------------------------------------------------- runway (sections + lanes scrolling past a now line)
WIDGETS.runway = {
  name: 'Runway', desc: 'Sections, chords and your parts scrolling past a fixed "now" line.', def: { w: 12, h: 3 }, min: { w: 3, h: 2 },
  opts: [{ k: 'window', label: 'Window (bars)', type: 'range', min: 4, max: 32, step: 1, def: 12 },
    { k: 'lanes', label: 'Lanes', type: 'select', options: [['mine', 'My parts'], ['all', 'All parts']], def: 'mine' },
    { k: 'chords', label: 'Show chords', type: 'toggle', def: true }],
  mount(host, C, o) {
    host.innerHTML = '<div class="w-run"></div>'; const cv = canvasIn(host.firstChild);
    const song = C.song, lanes = myLanes(C, o), win = (o.window || 12) * song.bpb;
    return {
      update(C) {
        const { g, w, h } = cv; if (!w) return; g.clearRect(0, 0, w, h);
        const labW = w > 420 ? 84 : 0, x0 = labW + 6, nowX = x0 + (w - x0) * 0.18, ppb = (w - nowX - 6) / (win * 0.82), L = song.length;
        const bx = (b) => nowX + (b - C.pos) * ppb;
        const secH = clamp(h * 0.2, 20, 34); let y = 4;
        g.font = `600 11px ${C.col.mono}`; g.textBaseline = 'middle';
        song.sections.forEach((s, i) => {
          const a = bx(s.start), b = bx(s.end); if (b < x0 || a > w) return;
          const cur = C.si === i, aa = Math.max(a, x0), bb = Math.min(b, w - 2);
          g.fillStyle = cur ? alpha(C.col.acc, 0.9) : alpha(secColor(C, s), 0.22); rr(g, aa, y, Math.max(2, bb - aa - 2), secH, 6); g.fill();
          if (bb - aa > 36) { g.fillStyle = cur ? '#101012' : C.col.ink; g.save(); g.beginPath(); g.rect(aa, y, bb - aa - 2, secH); g.clip(); g.fillText(s.name.toUpperCase(), aa + 8, y + secH / 2 + 0.5); g.restore(); }
        });
        y += secH + 6;
        if (o.chords !== false && h > 150 && song.chords.length) {
          g.font = `500 ${clamp(h * 0.07, 11, 15)}px ${C.col.mono}`; g.fillStyle = C.col.ink;
          let lastX = -1e9; song.chords.forEach((c, i) => { const x = bx(c.b); if (x < x0 || x > w - 20) return; const tw = g.measureText(c.name).width + 10; if (x - lastX < tw && i !== C.ci) return; lastX = x; g.globalAlpha = i === C.ci ? 1 : 0.55; g.fillText(c.name, x + 3, y + 8); g.fillStyle = alpha('#ffffff', 0.2); g.fillRect(x, y, 1, 16); g.fillStyle = C.col.ink; });
          g.globalAlpha = 1; y += 20;
        }
        const laneH = lanes.length ? clamp((h - y - 6) / lanes.length, 14, 46) : 0;
        const cols = [C.col.ink, C.col.acc2, C.col.acc3, C.col.acc, C.col.dim, C.col.acc2];
        lanes.forEach((p, li) => {
          const ly = y + li * laneH; g.fillStyle = alpha('#ffffff', 0.04); rr(g, x0, ly + 1, w - x0 - 4, laneH - 3, 5); g.fill();
          if (labW) { g.font = `11px ${C.col.mono}`; g.fillStyle = C.col.dim; g.textBaseline = 'middle'; g.fillText(clip(g, p.name.replace(/\s*\(.*\)/, ''), labW - 10), 8, ly + laneH / 2); }
          const b0 = Math.max(0, Math.floor((C.pos - 1) / song.bpb)), b1 = Math.min(Math.ceil(L / song.bpb), Math.ceil((C.pos + win) / song.bpb));
          for (let b = b0; b < b1; b++) {
            const v = p.bars?.[b] || 0; if (v <= 0.02) continue;
            const x = bx(b * song.bpb), bw = song.bpb * ppb - 2; if (x + bw < x0 || x > w) continue;
            const mine = C.myParts.some((m) => m.part.id === p.id); const secId = song.sections.find((s) => b * song.bpb >= s.start && b * song.bpb < s.end)?.id;
            const live = !!p.live[secId] && (!C.me || p.live[secId].who === C.me.id);
            const hh = Math.max(3, (laneH - 8) * (0.35 + 0.65 * v)), xx = Math.max(x, x0);
            g.fillStyle = alpha(cols[li % cols.length], live ? 0.95 : 0.35); rr(g, xx, ly + (laneH - hh) / 2, Math.max(1, x + bw - xx), hh, 3); g.fill();
          }
        });
        g.fillStyle = '#fff'; g.fillRect(nowX - 1, 2, 2, h - 4);
        g.fillStyle = C.col.acc; g.beginPath(); g.moveTo(nowX - 5, 0); g.lineTo(nowX + 5, 0); g.lineTo(nowX, 6); g.fill();
      }, destroy() { cv.destroy(); },
    };
    function clip(g, t, w) { while (t.length > 2 && g.measureText(t).width > w) t = t.slice(0, -2) + '…'; return t; }
  },
};

// ---------------------------------------------------------------- tape deck (thin-line illustration)
WIDGETS.tape = {
  name: 'Tape deck', desc: 'A line-drawn tape deck: the tape moves from one reel to the other as the song plays.', def: { w: 4, h: 3 }, min: { w: 3, h: 2 }, opts: [],
  mount(host, C) {
    host.innerHTML = `<div class="w-tape"><svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid meet" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round">
      <rect x="6" y="6" width="308" height="168" rx="14" opacity=".35"/>
      <rect x="26" y="20" width="268" height="104" rx="10" opacity=".55"/>
      <g class="rl"><circle class="reel" cx="92" cy="72" r="40"/><circle cx="92" cy="72" r="14"/><g class="sp"><line x1="92" y1="58" x2="92" y2="66"/><line x1="104" y1="79" x2="98" y2="75"/><line x1="80" y1="79" x2="86" y2="75"/></g></g>
      <g class="rr"><circle class="reel" cx="228" cy="72" r="26"/><circle cx="228" cy="72" r="14"/><g class="sp"><line x1="228" y1="58" x2="228" y2="66"/><line x1="240" y1="79" x2="234" y2="75"/><line x1="216" y1="79" x2="222" y2="75"/></g></g>
      <path class="tp" d="M 92 112 L 118 150 L 202 150 L 228 98" opacity=".8"/>
      <rect x="140" y="140" width="40" height="14" rx="3"/><circle cx="125" cy="150" r="3"/><circle cx="195" cy="150" r="3"/>
      <path d="M 40 36 L 70 36 M 250 36 L 280 36" opacity=".5"/></svg>
      <div class="ct"><span class="t"></span><span class="s"></span></div></div>`;
    const lr = host.querySelector('.rl'), rrl = host.querySelector('.rr'), rl = host.querySelectorAll('.reel'), t = host.querySelector('.t'), s = host.querySelector('.s');
    const spL = lr.querySelector('.sp'), spR = rrl.querySelector('.sp'), tp = host.querySelector('.tp');
    return {
      update(C) {
        const p = clamp(C.pos / C.song.length, 0, 1), rL = 40 - 20 * p, rR = 26 + 20 * p;
        rl[0].setAttribute('r', rL.toFixed(1)); rl[1].setAttribute('r', rR.toFixed(1));
        spL.style.transform = `rotate(${(C.pos * 28) % 360}deg)`; spR.style.transform = `rotate(${(C.pos * 28 * (rL / rR)) % 360}deg)`;
        spL.style.transformOrigin = '92px 72px'; spR.style.transformOrigin = '228px 72px';
        tp.setAttribute('d', `M 92 ${72 + rL} L 118 150 L 202 150 L 228 ${72 + rR}`);
        const secs = C.pos * 60 / C.tempo;
        setText(t, fmtT(secs)); setText(s, ' / ' + fmtT(C.song.length * 60 / C.tempo));
      },
    };
  },
};

// ---------------------------------------------------------------- ring (radial song clock)
WIDGETS.ring = {
  name: 'Song ring', desc: 'The song as a circle: sections on the outside, your parts inside, a hand sweeping round.', def: { w: 4, h: 4 }, min: { w: 2, h: 2 }, opts: [{ k: 'lanes', label: 'Inner rings', type: 'select', options: [['mine', 'My parts'], ['all', 'All parts']], def: 'mine' }],
  mount(host, C, o) {
    const song = C.song, L = song.length, lanes = myLanes(C, o).slice(0, 4);
    const pt = (r, a) => [r * Math.sin(a), -r * Math.cos(a)];
    const arc = (r, a0, a1) => { const [x0, y0] = pt(r, a0), [x1, y1] = pt(r, a1); return `M${x0.toFixed(2)} ${y0.toFixed(2)}A${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`; };
    const ang = (b) => (b / L) * Math.PI * 2 * 0.9999;
    let svg = `<svg viewBox="-100 -100 200 200" fill="none" stroke-linecap="round">`;
    song.sections.forEach((s, i) => { svg += `<path class="seg" data-i="${i}" d="${arc(90, ang(s.start) + 0.012, ang(s.end) - 0.012)}" stroke="currentColor" stroke-width="5" opacity=".28"/>`; });
    lanes.forEach((p, li) => {
      const r = 78 - li * 9; svg += `<circle r="${r}" stroke="currentColor" stroke-width=".5" opacity=".18"/>`;
      const nb = Math.ceil(L / song.bpb); let run = null;
      const flush = (b) => { if (run != null) { svg += `<path d="${arc(r, ang(run * song.bpb), ang(b * song.bpb))}" stroke="${['#fff', 'var(--acc2)', 'var(--acc3)', 'var(--acc)'][li % 4]}" stroke-width="4" opacity=".85"/>`; run = null; } };
      for (let b = 0; b < nb; b++) { const on = (p.bars?.[b] || 0) > 0.12; if (on && run == null) run = b; if (!on) flush(b); } flush(nb);
    });
    svg += `<g class="hand"><line x1="0" y1="-6" x2="0" y2="-96" stroke="#fff" stroke-width="1.4"/><circle cy="-96" r="2.6" fill="var(--acc)" stroke="none"/></g><circle r="3" fill="#fff" stroke="none"/></svg>`;
    host.innerHTML = `<div class="w-ring">${svg}<div class="mid"><b></b><small></small></div></div>`;
    const hand = host.querySelector('.hand'), segs = [...host.querySelectorAll('.seg')], nm = host.querySelector('.mid b'), sm = host.querySelector('.mid small');
    let lastSi = -2;
    return {
      update(C) {
        hand.style.transform = `rotate(${(C.pos / L) * 360}deg)`;
        if (C.si !== lastSi) { lastSi = C.si; segs.forEach((s, i) => { s.setAttribute('opacity', i === C.si ? 1 : 0.28); s.setAttribute('stroke', i === C.si ? 'var(--acc)' : 'currentColor'); }); }
        setText(nm, C.cur ? C.cur.name : '—'); setText(sm, C.cur ? `BAR ${C.secBar + 1}/${Math.max(1, Math.round(C.secBars))}` : '');
      },
    };
  },
};

// ---------------------------------------------------------------- keys (keyboard + falling notes)
const BLACK = [1, 3, 6, 8, 10];
WIDGETS.keys = {
  name: 'Keys', desc: 'Your keyboard: notes fall onto the keys you should play. Taller = more room for the notes, not taller keys.', def: { w: 12, h: 4 }, min: { w: 4, h: 2 },
  opts: [{ k: 'span', label: 'Keys shown', type: 'select', options: [['auto', 'Fit to width'], ['2', '2 octaves'], ['3', '3 octaves'], ['4', '4 octaves'], ['5', '5 octaves'], ['6', '6 octaves'], ['7', '7 octaves']], def: 'auto' },
    { k: 'look', label: 'Look-ahead (beats)', type: 'range', min: 2, max: 16, step: 1, def: 6 },
    { k: 'parts', label: 'Parts', type: 'select', options: [['mine', 'My keys parts'], ['all', 'Every keys part']], def: 'mine' },
    { k: 'legend', label: 'Show legend', type: 'toggle', def: true }],
  mount(host, C, o) {
    host.innerHTML = '<div class="w-keys"><div class="lg"></div></div>'; const box = host.firstChild, lg = box.querySelector('.lg');
    const cv = canvasIn(box), song = C.song, look = o.look || 6;
    const cand = song.parts.filter((p) => song.notes[p.id]);
    const mine = o.parts === 'all' || !C.me ? cand : cand.filter((p) => Object.values(p.live).some((v) => v.who === C.me.id));
    const none = !mine.length && o.parts !== 'all' && !!C.me;
    const use = (none ? [] : mine.length ? mine : cand).slice(0, 4);
    if (none) { const n = document.createElement('div'); n.className = 'nokeys'; n.textContent = `No keys parts for ${C.me.name} in this song`; box.appendChild(n); }
    // notes you play: only inside sections where that part is yours, sorted for quick window lookups
    const notes = use.map((p, pi) => ({ p, pi, ns: song.notes[p.id].filter((n) => { const sc = song.sections.find((s) => n[1] >= s.start && n[1] < s.end); const v = sc && p.live[sc.id]; return v && (!C.me || o.parts === 'all' || v.who === C.me.id); }).sort((a, b) => a[1] - b[1]) }));
    const all = notes.flatMap((x) => x.ns.map((n) => n[0])).sort((a, b) => a - b), med = all.length ? all[Math.floor(all.length / 2)] : 60;
    const colors = [C.col.acc, C.col.acc2, C.col.acc3, C.col.ink];
    const rig = C.me && (song.performers.find((q) => q.id === C.me.id)?.rigs || []).find((r) => r.kind === 'keys');
    lg.innerHTML = use.map((p, i) => `<span><i style="background:${colors[i % 4]}"></i>${esc(p.name.replace(/\s*\(.*\)/, ''))}<small>${esc(p.instrument || '')}</small></span>`).join('') + (rig ? `<span class="rig">${esc(rig.controller || '')}</span>` : '');
    const geo = () => {
      const { w, h } = cv; const oct = o.span && o.span !== 'auto' ? +o.span : clamp(Math.floor(w / 230), 2, 7);
      const low = clamp(12 * Math.floor((med - 6 * oct) / 12), 12, 108 - 12 * oct), high = low + 12 * oct;
      const wk = []; for (let n = low; n <= high; n++) if (!BLACK.includes(n % 12)) wk.push(n);
      const kw = w / wk.length, keyH = clamp(h * 0.42, 44, 118), laneH = h - keyH;
      const xOf = (n) => { const wi = wk.filter((k) => k < n).length; return BLACK.includes(n % 12) ? wi * kw - kw * 0.3 : wi * kw; };
      return { low, high, wk, kw, keyH, laneH, xOf, bw: (n) => (BLACK.includes(n % 12) ? kw * 0.6 : kw) };
    };
    const lo = (ns, t) => { let a = 0, b = ns.length; while (a < b) { const m = (a + b) >> 1; if (ns[m][1] < t) a = m + 1; else b = m; } return a; };
    return {
      update(C) {
        const { g, w, h } = cv; if (!w) return; g.clearRect(0, 0, w, h);
        const G = geo(), { kw, keyH, laneH, xOf, bw } = G, ky = laneH;
        // lane guides
        g.fillStyle = alpha('#ffffff', 0.025); g.fillRect(0, 0, w, laneH);
        G.wk.forEach((n, i) => { if (n % 12 === 0 || n % 12 === 5) { g.fillStyle = alpha('#fff', n % 12 === 0 ? 0.1 : 0.05); g.fillRect(i * kw, 0, 1, laneH); } });
        if (rig?.split) { const sx = xOf(rig.split); g.fillStyle = alpha(C.col.acc, 0.6); g.fillRect(sx, 0, 1.5, h); g.fillStyle = C.col.dim; g.font = `10px ${C.col.mono}`; g.fillText('SPLIT', sx + 4, 12); }
        // sounding now
        const on = new Map();
        // falling notes
        notes.forEach(({ ns, pi }) => {
          for (let i = lo(ns, C.pos - 8); i < ns.length; i++) {
            const [p, s, d] = ns[i]; if (s > C.pos + look) break; const e = s + d; if (e < C.pos) continue;
            if (p < G.low || p > G.high) continue;
            if (s <= C.pos && e > C.pos) on.set(p, pi);
            const y1 = laneH * (1 - (s - C.pos) / look), y0 = laneH * (1 - (e - C.pos) / look), top = Math.max(0, y0), bot = Math.min(laneH, y1);
            if (bot <= top) continue;
            const x = xOf(p) + 1, ww = bw(p) - 2, near = s - C.pos < 1;
            g.fillStyle = alpha(colors[pi % 4], s <= C.pos ? 0.95 : near ? 0.9 : 0.55); rr(g, x, top, ww, Math.max(4, bot - top - 1), 3); g.fill();
            if (!near && s > C.pos) { g.strokeStyle = alpha(colors[pi % 4], 0.8); g.lineWidth = 1; g.stroke(); }
          }
        });
        // keys
        G.wk.forEach((n, i) => { const lit = on.get(n); g.fillStyle = lit != null ? colors[lit % 4] : '#d9d9dc'; rr(g, i * kw + 1, ky, kw - 2, keyH - 1, 4); g.fill();
          if (lit == null) { g.fillStyle = alpha('#000', 0.1); g.fillRect(i * kw + 1, ky + keyH - 8, kw - 2, 7); }
          if (n % 12 === 0) { g.fillStyle = lit != null ? '#101012' : '#6c6c70'; g.font = `9px ${C.col.mono}`; g.fillText('C' + (Math.floor(n / 12) - 1), i * kw + 4, ky + keyH - 8); } });
        for (let n = G.low; n <= G.high; n++) if (BLACK.includes(n % 12)) { const lit = on.get(n); g.fillStyle = lit != null ? colors[lit % 4] : '#17171a'; rr(g, xOf(n), ky, bw(n), keyH * 0.62, 3); g.fill(); if (lit == null) { g.strokeStyle = alpha('#fff', 0.12); g.lineWidth = 1; g.stroke(); } }
        g.fillStyle = alpha('#fff', 0.2); g.fillRect(0, ky - 1, w, 1);
        const hasNow = on.size > 0; toggle(box, 'hot', hasNow);
        lg.style.display = (o.legend !== false && h > 150 && use.length) ? '' : 'none';
      }, destroy() { cv.destroy(); },
    };
  },
};

// ---------------------------------------------------------------- pads (digital buttons)
function padSet(C, o) {
  const song = C.song, set = o.set || 'backing';
  if (set === 'sections') return song.sections.map((s, i) => ({ key: 's' + i, label: s.name, sub: `bar ${s.bar}`, type: 'jump', i }));
  if (set === 'cues') return [{ key: 'flash', label: 'Flash', sub: 'screen cue', type: 'flash' }, { key: 'count', label: 'Count', sub: 'bar count-in', type: 'count' }, { key: 'back', label: 'Back', sub: 'section', type: 'back' }, { key: 'stop', label: 'Stop', sub: 'all', type: 'stop' }];
  const groups = {}; // backing: one mute toggle per role, only for parts that are NOT yours
  song.parts.forEach((p) => { const mineAll = Object.values(p.live).some((v) => C.me && v.who === C.me.id); if (mineAll) return; const r = p.role || 'audio'; (groups[r] = groups[r] || []).push(p.id); });
  return Object.entries(groups).slice(0, 12).map(([r, ids]) => ({ key: 'r' + r, label: ROLE_NAMES[r] || r, sub: `${ids.length} part${ids.length > 1 ? 's' : ''}`, type: 'mute', ids }));
}
WIDGETS.pads = {
  name: 'Pads', desc: 'Digital pads: mute/unmute backing groups, jump to a section, or flash / count / stop.', def: { w: 4, h: 3 }, min: { w: 2, h: 1 },
  opts: [{ k: 'set', label: 'Pad set', type: 'select', options: [['backing', 'Backing on/off'], ['sections', 'Jump to section'], ['cues', 'Cues & transport']], def: 'backing' }],
  mount(host, C, o) {
    const pads = padSet(C, o);
    host.innerHTML = `<div class="w-pads">${pads.map((p, i) => `<button class="pad" data-i="${i}"><span class="l">${esc(p.label)}</span><span class="s">${esc(p.sub || '')}</span><i class="led"></i></button>`).join('') || '<div class="empty">No pads for this song</div>'}</div>`;
    const btns = [...host.querySelectorAll('.pad')];
    host.firstChild.addEventListener('click', (e) => {
      const b = e.target.closest('.pad'); if (!b) return; const p = pads[+b.dataset.i];
      if (p.type === 'flash') C.set('flash', !C.settings.flash); else if (p.type === 'count') C.set('count', !C.settings.count);
      else if (!C.canControl) C.toast('Controls are locked: tap LOCK in the top bar');
      else if (p.type === 'jump') C.act.fire(p.i); else if (p.type === 'back') C.act.back(); else if (p.type === 'stop') C.act.stop();
      else if (p.type === 'mute') { const on = !C.padOff[p.key]; C.padOff[p.key] = on; C.act.mute(p.ids, on); }
    });
    return {
      update(C) {
        btns.forEach((b, i) => { const p = pads[i]; let on = false;
          if (p.type === 'mute') on = !C.padOff[p.key]; else if (p.type === 'jump') on = C.si === p.i; else if (p.type === 'flash') on = !!C.settings.flash; else if (p.type === 'count') on = !!C.settings.count;
          toggle(b, 'on', on); toggle(b, 'q', p.type === 'jump' && C.queued && C.nxt === C.song.sections[p.i]); });
      },
    };
  },
};

// ---------------------------------------------------------------- looper (loop station on Live clip slots, lls/loops.py)
const LOOP_TXT = { empty: ['Record', 'tap to record'], recording: ['Recording', 'tap to close the loop'], playing: ['Playing', 'tap to switch off'], stopped: ['Off', 'tap to play'] };
WIDGETS.looper = {
  name: 'Looper', desc: 'Loop station: tap to record what you play (starts on the next bar), tap again to close the loop and hear it, tap to switch it off and on. Each lane is a layer; the loop plays on through the song.',
  def: { w: 4, h: 3 }, min: { w: 2, h: 2 }, opts: [],
  mount(host, C) {
    host.innerHTML = '<div class="w-loop"><div class="lp-lanes"></div><div class="lp-src"></div></div>';
    const box = host.querySelector('.lp-lanes'), srcEl = host.querySelector('.lp-src');
    let lanes = [], src = '', msg = '', last = 0, inflight = false, built = '', armed = null, armT = 0;
    const paint = () => {
      const key = lanes.map((l) => l.k).join(',') + '|' + msg;
      if (key !== built) {
        built = key;
        box.innerHTML = lanes.length
          ? lanes.map((l) => `<div class="lp" data-k="${l.k}"><button class="pad lpb" data-k="${l.k}"><span class="l">Loop ${l.k}</span><span class="s"></span><i class="led"></i></button><button class="lpx" data-k="${l.k}" title="Throw this loop away">CLEAR</button></div>`).join('')
          : `<div class="empty">${esc(msg || 'No loop lanes in the open set')}</div>`;
      }
      box.querySelectorAll('.lp').forEach((el) => {
        const l = lanes.find((x) => x.k === +el.dataset.k); if (!l) return;
        const b = el.querySelector('.lpb'), [name, hint] = LOOP_TXT[l.state] || LOOP_TXT.empty;
        setText(b.querySelector('.l'), `Loop ${l.k} · ${name}`); setText(b.querySelector('.s'), l.queued ? 'waiting for the bar…' : hint);
        toggle(b, 'on', l.state === 'playing'); toggle(b, 'rec', l.state === 'recording'); toggle(b, 'q', l.queued);
        const x = el.querySelector('.lpx'); x.hidden = l.state === 'empty'; toggle(x, 'arm', armed === l.k); setText(x, armed === l.k ? 'SURE?' : 'CLEAR');
      });
      setText(srcEl, lanes.length && src ? `records: ${src}` : '');
    };
    const refresh = () => {
      last = performance.now(); if (inflight) return; inflight = true;
      C.act.loops().then((r) => { lanes = r.lanes || []; src = r.source || ''; msg = ''; }, (e) => { lanes = []; msg = e.message; })
        .finally(() => { inflight = false; paint(); });
    };
    box.addEventListener('click', (e) => {
      const x = e.target.closest('.lpx'), b = e.target.closest('.lpb');
      if (x) {
        const k = +x.dataset.k;
        if (armed !== k) { armed = k; clearTimeout(armT); armT = setTimeout(() => { armed = null; paint(); }, 2500); paint(); return; }   // two taps: a misfire on stage costs a take
        armed = null; C.act.loop(k, 'clear').then(refresh);
      } else if (b) { armed = null; C.act.loop(+b.dataset.k, 'tap').then(refresh); }
    });
    return { update(C) { if (!C.me) { if (msg !== 'Pick who you are in the top bar') { lanes = []; msg = 'Pick who you are in the top bar'; paint(); } return; } if (performance.now() - last > 450) refresh(); }, destroy() { clearTimeout(armT); } };
  },
};

// ---------------------------------------------------------------- sections list
WIDGETS.sections = {
  name: 'Sections', desc: 'Every section; tap to jump (when controls are unlocked). Short = a strip of chips.', def: { w: 3, h: 5 }, min: { w: 2, h: 1 }, opts: [],
  mount(host, C) {
    const song = C.song;
    host.innerHTML = `<div class="w-secs"><ol>${song.sections.map((s, i) => `<li data-i="${i}"><b>${esc(s.name)}${s.vamp ? ' ∞' : ''}</b><small>bar ${s.bar} · ${+s.bars.toFixed(1)}</small></li>`).join('')}<li data-i="${song.sections.length}" class="stop"><b>■ Stop</b></li></ol></div>`;
    const lis = [...host.querySelectorAll('li')]; let last = -2;
    host.firstChild.addEventListener('click', (e) => { const li = e.target.closest('li'); if (!li) return; if (!C.canControl) return C.toast('Controls are locked: tap LOCK in the top bar'); C.act.fire(+li.dataset.i); });
    return {
      update(C) {
        const k = C.si * 100 + (C.queued ? C.ni : -1); if (k === last) return; last = k;
        lis.forEach((li, i) => { toggle(li, 'cur', i === C.si); toggle(li, 'q', C.queued && i === C.ni); });
        const cur = lis[C.si]; if (cur && cur.offsetParent) { const o = host.firstChild; const t = cur.offsetTop - o.clientHeight / 3, l = cur.offsetLeft - o.clientWidth / 3; o.scrollTo({ top: t, left: l, behavior: 'smooth' }); }
      },
    };
  },
};

// ---------------------------------------------------------------- setlist
WIDGETS.songs = {
  name: 'Setlist', desc: 'The setlist; tap a song to switch to it.', def: { w: 3, h: 5 }, min: { w: 2, h: 2 }, opts: [],
  mount(host, C) {
    const songs = C.songs;
    host.innerHTML = `<div class="w-songs"><ol>${songs.map((s) => `<li data-i="${s.i}"><b>${s.i + 1}. ${esc(s.title)}</b><small>${s.tempo ? Math.round(s.tempo) + ' BPM' : ''}${s.built ? '' : ' · not built'}</small></li>`).join('') || '<li class="dim"><b>No setlist</b></li>'}</ol></div>`;
    const lis = [...host.querySelectorAll('li[data-i]')];
    host.firstChild.addEventListener('click', (e) => { const li = e.target.closest('li[data-i]'); if (!li) return; if (!C.canControl) return C.toast('Controls are locked: tap LOCK in the top bar'); C.act.openSong(+li.dataset.i); });
    return { update(C) { lis.forEach((li, i) => toggle(li, 'cur', i === C.songIdx)); } };
  },
};

// ---------------------------------------------------------------- go / back / stop
WIDGETS.go = {
  name: 'Go', desc: 'The big context-aware Go button (next section / start / next song), plus Back and Stop.', def: { w: 4, h: 3 }, min: { w: 2, h: 2 }, opts: [],
  mount(host, C) {
    host.innerHTML = `<div class="w-go"><button class="gob"><b>Go</b><small></small></button><div class="r"><button class="bk">◀ Back</button><button class="sp">■ Stop</button></div></div>`;
    const gob = host.querySelector('.gob'), b = gob.querySelector('b'), s = gob.querySelector('small');
    const guard = (f) => () => (C.canControl ? f() : C.toast('Controls are locked: tap LOCK in the top bar'));
    gob.addEventListener('click', guard(() => C.act.go())); host.querySelector('.bk').addEventListener('click', guard(() => C.act.back())); host.querySelector('.sp').addEventListener('click', guard(() => C.act.stop()));
    return { update(C) { const g = C.go || { label: 'Go', sub: '' }; setText(b, g.label); setText(s, g.sub || ''); toggle(gob, 'off', g.action === 'none'); } };
  },
};

// ---------------------------------------------------------------- you play (your parts now / next)
WIDGETS.parts = {
  name: 'You play', desc: 'Which of your parts are live right now and in the next section, with their sounds.', def: { w: 4, h: 3 }, min: { w: 2, h: 1 }, opts: [],
  mount(host, C) {
    host.innerHTML = '<div class="w-parts"><div class="lbl dm">YOU PLAY</div><ul></ul></div>'; const ul = host.querySelector('ul'); let last = '';
    return {
      update(C) {
        const key = C.si + ':' + C.ni + ':' + C.me?.id; if (key === last) return; last = key;
        const cs = C.cur?.id, ns = C.nxt?.id;
        if (!C.myParts.length) { ul.innerHTML = `<li class="idle"><b>${esc(C.me ? C.me.name : 'Everyone')}</b><small>${esc(C.whoLine || 'no live parts')}</small></li>`; return; }
        ul.innerHTML = C.myParts.map((m) => { const now = !!m.part.live[cs], nxt = !!m.part.live[ns];
          return `<li class="${now ? 'now' : nxt ? 'nxt' : 'idle'}"><i></i><b>${esc(m.part.name.replace(/\s*\(.*\)/, ''))}</b><small>${esc(m.part.instrument || m.part.role || '')}</small><em>${now ? (nxt ? 'NOW → NEXT' : 'NOW') : nxt ? 'NEXT' : '—'}</em></li>`; }).join('');
      },
    };
  },
};

// ---------------------------------------------------------------- clock / tempo
WIDGETS.clock = {
  name: 'Clock', desc: 'Tempo, bar and time.', def: { w: 2, h: 2 }, min: { w: 2, h: 1 }, opts: [],
  mount(host, C) {
    host.innerHTML = '<div class="w-clock"><div class="bpm"></div><div class="bar"></div><div class="tm"></div></div>';
    const a = host.querySelector('.bpm'), b = host.querySelector('.bar'), t = host.querySelector('.tm');
    return { update(C) { setText(a, `${Math.round(C.tempo)} BPM · ${C.song.ts[0]}/${C.song.ts[1]}`); setText(b, `BAR ${Math.max(1, C.bar)}`); setText(t, fmtT(Math.max(0, C.pos) * 60 / C.tempo)); } };
  },
};

export const WIDGET_ORDER = ['section', 'next', 'chord', 'overview', 'runway', 'keys', 'pads', 'looper', 'tape', 'ring', 'parts', 'sections', 'songs', 'go', 'clock'];
export const MINS = Object.fromEntries(Object.entries(WIDGETS).map(([k, v]) => [k, v.min]));
