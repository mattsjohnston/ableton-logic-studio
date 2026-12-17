# Stage Deck: a personal performance screen per musician

`/stage` (served by the same UI server as Show mode; on a phone or iPad use the link in Show → Phones). Pick who you are, and you get
views made of widgets: where you are in the song, the next cue, the chord now and coming, the whole song as a waveform with a sliding
window, a runway of your parts, your keyboard with falling notes, pads, a tape deck, a ring clock, setlist and Go. The look is "E4"
(flat dark chrome, black screen, thin-line drawings); themes: Coral, Amber, Ice, Mono.

## Using it
- **Top bar** (the only physical-looking controls): who you are, view tabs, song ‹ ›, FLASH (screen flash on section change),
  COUNT (big beat count in the last bar before a change), LOCK/LIVE (section and song taps are ignored while locked; default locked
  except for Conductor), brightness knob, THEME, EDIT.
- **Edit** a view: drag widgets, drag edges/corners to resize, ⚙ for the widget's settings (e.g. Keys: octaves shown, look-ahead,
  which parts), ✕ to remove, ＋ Widget to add, plus duplicate/delete/rename/reset view and ＋ for a new view. On a phone (4 columns)
  the layout is derived from the wide one until you edit it there ("Reset phone layout" goes back to auto).
- Widgets adapt to their size: Section/Next/Chord drop detail down to a single line; Keys keeps key height and gives extra height to
  the falling-note lane; Sections turns into a strip of chips when short; Pads grow a column per ~96px.
- **Preview mode** runs when Live isn't connected (or `?demo=1`): a local clock plays the song so you can lay out views at home.
  URL helpers: `?who=<id>`, `?view=<id>`, `?edit=1`, `?idx=<setlist position>`, `?lineup=<id>`.

## Data
- Position: `/api/show/state` (AbletonOSC: scene + beats into the section + tempo). The page polls every 250 ms and runs its own clock
  from tempo in between, so beats, bars, chord changes and the count never wait on Wi-Fi; each poll nudges the clock (snaps if more
  than half a beat off).
- Song: `/api/stage/song` (sections, who plays what live, per-bar activity, the mix waveform if `song.mix` exists, notes of live MIDI
  parts for the keys widget). Cached on file mtimes.
- **Chords**: if `song.json` has `"chords": [{"b": <beat>, "name": "Em7"}, ...]` (beats from bar 1, same as sections) that is used and
  shown as exact. Otherwise they are detected from the MIDI of harmonic parts (one reading per half bar) and the chord widget says
  "~ from MIDI": good for a guide, not gospel. Logic chord-track data can be put in that `chords` list.
- Keyboard split: optional `"split": <MIDI note>` on a keys rig in `band.json` draws a split line on the keys widget.
- Layouts: `stage.json` at the repo root (committed, so both Macs share views). Device settings (theme, brightness, flash, count, who) stay
  in the browser. Last save wins if two devices edit the same performer at once.
- **Looper** (loop station, `lls/loops.py`): each player with a live sound gets 2 loop lanes (`performers[i].loops` in band.json: 0-4;
  `"options": {"loops": false}` in song.json turns it off). Tap = record (starts on the next bar), tap = close the loop and play it,
  tap = off, tap = on. CLEAR (two taps) throws the loop away. Each lane is one layer (a Live track plays one clip at a time).
  In Live the lanes are audio tracks that record into one extra scene, "LOOPS", after STOP; they have no stop buttons except in the LOOPS slot (Live ignores an empty slot without one) and the STOP
  row, so a loop plays on through every section and ends with the song's STOP. The server points a lane's "Audio From" at the
  player's own track (post FX; the sound live in the current section on a shared keyboard) just before it records.
  `GET /api/stage/loops`, `POST /api/stage/loop`; permission "Record and toggle own loops". Preview mode has two pretend lanes.
- **Sounds** (`lls/sounds.py`, the ♪ SOUNDS button in the top bar; built in, not a widget): a live keys part can carry up to 3 *alternate*
  sounds besides its own Analog Lab preset, and the player flips between them during the show. In the app, Lineup → the ♪ button on a
  live Analog Lab part → pick from the sounds already in your songs (real Logic-derived states, copied into the song as
  `instruments/<part>.altN.aupreset` and listed in the part's `"alternates"` in song.json) → rebuild. In Live each alternate is a
  clone of the part's track, same MIDI input and clips, named `<main track> ~N <preset>` and muted; flipping mutes the others and
  unmutes the chosen one (so it costs one more Analog Lab per alternate). Live's own mute buttons do the same by hand.
  `GET /api/stage/sounds`, `POST /api/stage/sound`; permission "Switch own instruments". A Backing pad that unmutes the whole part
  leaves the unchosen alternates muted, and a loop lane records the sound that is on. Preview mode has one pretend part.
  **Not yet tried in Live**: the muted-clone flip and the build were checked against the file format and a fake Live only.
  Sounds not already in a song (the 12,000 library presets) can't be added yet: the library files aren't the state Live loads.
- **Load / Go on a song that isn't built yet** builds just that song (its own lineup) in the background, then opens it in Live. The Go pad says "Building…" for about a minute; no trip to the Setlists tab. (A built show, Setlists → Build show, is still the way to get one-file shows and fallback mixes.)
- Pads: "Backing on/off" mutes the Live tracks of a role group (POST `/api/stage/pad`, mute only: solo is left alone); "Jump to section"
  and "Cues" pads reuse Show mode's fire/stop.
- A lineup can name a performer that `band.json` doesn't have (renamed/removed): they still appear in the picker, flagged.

## Connecting devices (latency)
- Same Wi-Fi as the laptop, link with the key (Show → Phones; a QR code of that link is not built yet). The stage show runs in Live without any of this.
- What matters on stage is not raw latency but jitter and drop-outs: cues are computed from the tempo on each device, so a late packet
  moves nothing; a dropped Wi-Fi only freezes the screen's *correction*, not its clock (it keeps running; a banner appears after 2 failed polls).
- Use a dedicated router or travel router for the band (no internet needed, no venue Wi-Fi, no client isolation), 5 GHz, fixed channel,
  devices on DHCP reservations. A phone hotspot or the Mac's Internet Sharing works in a pinch; a wired Ethernet/USB-C iPad adapter
  is the most reliable for a keyboard player who doesn't move.
- Pads/Go/section taps are HTTP POSTs to the laptop and then OSC to Live: roughly 30-80 ms plus Live's launch quantize (1 bar).
- Not done yet: server push (SSE/WebSocket) and AbletonOSC beat listeners instead of polling; a QR code image in the Phones dialog.

## Files
`lls/stage.py` (chords, layout storage), `lls/loops.py` (loop lanes), `lls/ui/server.py` (`/api/stage/*`), `lls/ui/static/stage.{html,css,js}`, `stage-grid.js`
(pure grid maths), `stage-widgets.js`, `fonts/` (bundled: the stage Wi-Fi has no internet). Tests: `tests/test_stage.py`,
`tests/js/stage_grid.test.mjs` (run by the Python test when `node` exists).
