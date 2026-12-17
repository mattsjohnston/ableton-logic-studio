# Plan v2: restructure the app, per-player access, live instrument switching

Status: **proposal, nothing built yet. Mockups of the new navigation and the Gear, Sounds and Access screens come first.** Written after the Stage Deck build. Decisions that need Matt J's call are marked **DECIDE**.

Principle: **the app is the source of truth, Live is the engine.** Nothing about the show should ever need editing in Live. Anything changed at runtime is either (a) applied to Live over AbletonOSC from app data, or (b) baked in by a rebuild. If Live drifts from the app, the app says so and offers "Re-apply".

---

## 1. Information architecture

### What's wrong now
`Arrange | Lineup | Band | Setlists` are four sibling tabs under a song picker. Band and Setlists are not parts of a song, and Lineup is a song thing that also lives in the header. Nothing is deep-linkable, and `app.js` is one 2,279-line file.

### New shape: four areas, a left rail, and routes

```
Songs      the library. A song is a thing you author.
  Song ▸ Arrange   sections, treatments per part, preview
       ▸ Parts     the parts, their instruments/sounds, stems
       ▸ Lineups   who plays what, per lineup (a lineup belongs to a song)
       ▸ Checks    what's wrong / what's accounted for (today's side panel)
Shows      setlists. A show is made of songs and sits above them.
  Show ▸ Running order   songs, lineup per song, notes, blocks/breaks
       ▸ Build & export  Live sets, fallback audio, printable order, the build log
       ▸ Rehearse        open in Live, section jump, links to the Stage
Band       who and what is on stage. Shared by every song and show.
  People   performers and their roles
  Gear     rigs and MIDI devices: ports, channels, zones, audio inputs, interface
  Sounds   each person's instrument palette (see section 4)
  Access   join links and permissions (see section 3)
Stage      the live screens
  Deck (what exists now), Conduct (host controls), Setup (device status, Live connection, sync check)
```

- **Routes** (hash router, no build step): `#/songs/<slug>/arrange`, `#/shows/<name>/build`, `#/band/gear`, `#/stage/setup`. The browser back button works and links can be shared.
- **Global bar** (top, E4 chassis): app area switcher, a context breadcrumb, the Live connection light, "Build" for the current song/show, undo/redo/save. The song picker becomes the Songs list page, not a header dropdown. The lineup picker moves into the song.
- **Code layout**: one small module per area (`songs/`, `shows/`, `band/`, `stage/`), shared `ui.css` tokens and components. Same vanilla ES modules as the Stage Deck, so there is still no build step.
- **Server**: split `server.py` by area. Same routes, plus the new ones below.

### Visual language
The E4 look, used throughout:
- chassis-dark frame and top bar, one black "screen" for the content;
- tiles and pills reused from the Stage;
- physical-style buttons only for always-there controls;
- digital toggles on the screen;
- line-art illustrations where they earn their place (the tape deck for Shows, a keyboard drawing for Gear).

Edit-heavy pages (Arrange, Lineups) need density, so they use the tile style but not the glass sheen.

---

## 2. Everything configurable from the app: what's missing today

| Need | Today | Plan |
|---|---|---|
| Keyboard on its own USB port | rig has `midi_port` + `midi_channel` (free text) | Gear page lists the real ports (see 2a); pick from a list instead of typing |
| Split keyboard / zones | `split` is read by the Stage but has no UI and no build support | zones are first-class (see 2b) |
| Change a rig's routing after build | rebuild | **Apply to Live** over OSC: `set/input_routing_type` + `channel` take the display name |
| Know if Live matches the app | nothing | **Sync check**: read each track's routing / monitoring / mute and diff against the app; "Re-apply" button |
| Live-only prefs (Track/Remote switches for ports, control surface slot) | manual in Live | one-time setup only. Setup page shows a checklist and detects what it can |

**2a. Detecting ports (verified in the AbletonOSC docs):** `/live/track/get/available_input_routing_types` returns the names Live offers for a track's input. External MIDI ports appear in that list. So the Gear page can show the ports that are actually connected and warn when a rig's port isn't present. **Caveat:** Live only lists ports whose *Track* switch is on, which is already a setup step.

**2b. Zones (splits and layers).** AbletonOSC can't filter by note range. Two ways to realise a split:
1. *Device-side*: the keyboard sends each zone on its own MIDI channel (the Impulse can do this). The app maps channel → instrument. Works today and is zero-latency.
2. *Rack-side*: lls builds an Instrument Rack whose chains have key ranges (Live's "Key zone"). This needs `als.py` changes and is the only way for a keyboard that can't split itself.
**Decided:** the keyboards don't split on-device, so the app has to. Rack-side zones (2) are required, not optional. Device-side channel mapping (1) is still supported for keyboards that can do it.

Data model additions (schema 2, with a migration; old files keep loading):
```json
"rigs": [{
  "id": "matt-keys", "kind": "keys",
  "device": {"port": "Impulse (MIDI)", "name": "Novation Impulse"},
  "zones": [
    {"id": "low",  "name": "Left hand",  "channel": 1, "range": [36, 59]},
    {"id": "high", "name": "Right hand", "channel": 2, "range": [60, 96]}
  ]
}]
```
Existing `midi_port`/`midi_channel` become a single full-range zone on load.

---

## 3. Per-player join links and permissions

**Flow:** the host (the Mac running the app) opens Band ▸ Access and creates an invite for each performer. Each person gets their own link (and a QR code). The link sets a cookie and goes straight to the Stage as *that* performer. There is no performer picker for them. Revoke or re-issue a link with one click.

**Storage:** tokens are secrets, so they go in `out/access.json` (per-Mac, gitignored, like `show-remote.json`). They must **never** go in `band.json`, which is committed and shared with Matt T. The *permission settings* (not secret) live in `band.json` under each performer.

**Permissions** (checked on the server on every request, not only hidden in the UI):

| Permission | Default player | Default conductor |
|---|---|---|
| view the Stage | yes | yes |
| change section (jump) | no | yes |
| next/back/stop (Go) | no | yes |
| change song | no | yes |
| mute/unmute own backing (pads) | yes | yes |
| switch own instruments | yes | yes |
| edit own layout | yes | yes |
| edit others' layouts / who-can-do-what | no | no (host only) |

Host = the local Mac session (loopback), who always has everything. Roles are presets ("Player", "Conductor", "Read-only") with per-person overrides.

**Open points (DECIDE):**
- Is a link per person plus a revocable cookie enough, or do you want a short PIN too? (Same-tailnet and same-Wi-Fi only, so I lean no.)
- **Decided:** "Conductor" is just a permission any player can be given. There's no special view.

Note: this is auth-adjacent. It's local to the show laptop, but it should get your explicit go-ahead before implementation.

---

## 4. Switching instruments in real time

### What Live can do for us (verified)
AbletonOSC can set a track's `arm`, `mute`, `current_monitoring_state`, and input routing type/channel, per track, at any time, with no rebuild. It can also set device parameters. So the instruments need to be **loaded ahead of time**, and *switching is just choosing which already-loaded track listens*.

### Model: the palette
- Each performer has a **palette**: the instruments they might play, as pre-built tracks (Analog Lab patches, drum racks, and so on). The builder already makes one MIDI track per instrument part; the palette is the same idea, but the choice belongs to the performer instead of the section.
- Each **zone** of each rig is **bound** to one palette item (or several, for a layer).
- The **song** supplies the default binding per section, from today's treatments, so the show behaves exactly as it does now if nobody touches anything.
- A **live override** replaces the section default until the next section, the end of the song, or "always until I change it" (the player's choice). The override lives in app/session state, not in Live's set, so it can't be lost by reloading Live.

### How a switch reaches Live
1. The player taps an instrument chip for a zone on their Stage screen.
2. The server checks the "switch own instruments" permission.
3. It sets monitoring/arm on the old and new tracks over OSC. Since monitoring isn't quantized, the change is effectively immediate (tens of ms).
4. The Stage widget updates from Live's reported state, not the tap, so the screen shows what is true.

### UI
- **Stage widget "Sounds"**: the rig drawn as a keyboard with its zones, each zone showing its instrument. Tap a zone, pick another instrument chip from the palette. It resizes like the other widgets, and the small size is a single row of chips.
- **Band ▸ Sounds** (setup): drag instruments from the palette onto zones, set layers and volumes, and define scenes ("Verse pad + lead", and so on).
- **Band ▸ Gear**: keyboards and zones, port detection, "Test" (shows incoming notes live).

### Limits to be honest about
- **CPU and RAM:** every palette item is loaded in Live all the time. A palette of 6 Analog Lab instances per player across 3 players is a lot. We'll cap or warn from measured CPU.
- **Latency:** not an issue for the switch itself. Routing changes are fine mid-song, but I'll test for hanging notes: switching while a key is held can leave the old instrument sounding, so we send a note-off sweep or let it ring out.
- **Hidden state:** the Live set must contain every instrument that any override might choose. Builds get bigger. Each performer's palette is bounded to what they listed.
- **Not verified yet:** whether `current_monitoring_state` is writable in the Live 12 build you use (the docs list it as both read-only and writable). **I need Live open with a built set to test it**, so this is the first spike.

---

## 5. Phases

0. **Spike (needs Live running):** confirm OSC monitoring/routing writes on a built set, and `available_input_routing_types` lists your USB keyboard. Output: a short verdict that confirms or changes sections 2 and 4.
1. **Foundation:** the shared design tokens, app shell, hash router, and the four-area IA, moving existing screens into place with **no behaviour change**. This is the biggest visible win and the lowest risk.
2. **Access:** per-person links, the `out/access.json` store, server-side permission checks, Band ▸ Access, QR code.
3. **Gear and zones:** schema 2 + migration, port detection, Gear page, Apply to Live, sync check.
4. **Sounds and switching:** palettes in the builder, Band ▸ Sounds, the Stage "Sounds" widget, overrides.
5. **Restyle** the remaining screens (Arrange, Lineups, Shows) to the E4 look, one at a time.

Tests per phase: unit tests for the new Python modules, the existing grid-style Node tests for layout code, a fake-Live test for each OSC write, and headless screenshots for every screen.

## 6. Risks
- Schema 2 migration touches `band.json` and every `song.json`: do it behind `lls migrate` with a backup and a dry run, and confirm with Matt T before it lands on `main`.
- Matt T's clone: `main` changes need to keep working with his data. Keep schema 1 readable for at least one release.
- A big restructure of `app.js` can regress working flows. Phase 1 keeps the old handlers, moves them, and adds screenshots + tests as it goes.

## Live spike result (16 Dec 2026, Live 12.4.25b3 beta, AbletonOSC, default set)
Checked against a running Live, restoring every value afterwards:
- `current_monitoring_state` (0 In, 1 Auto, 2 Off) can be **written** at runtime and reads back. Instrument switching by monitoring works.
- `arm` can be written and reads back.
- `input_routing_type` can be **written by display name** (tried "Computer Keyboard", restored "All Ins"). Routing changes apply without a rebuild.
- `available_input_routing_types` lists the MIDI sources Live sees (`All Ins`, `Computer Keyboard`, other MIDI tracks, `No Input`); `available_input_routing_channels` lists `All Channels`, `Ch. 1` to `Ch. 16`.
- **Not tested:** a real USB keyboard appearing in the port list (none connected on this Mac), and writing `input_routing_channel`. Rack key ranges are still untested in Live.
- Exposed in the app as `GET /api/live/ports`; the Band page's MIDI port field offers what Live sees.


## How an edit reaches Live (the rule)
Every change in the app is saved to the project (`song.json` / `band.json`), so the next Build includes it. When that song's set is already
open in Live and the change *can* be pushed live, the app also pushes it over OSC at once, so you can keep tuning without rebuilding.
Changes that can't (new treatments, section edits, lineups, instruments, MIDI) need a Build and reopen.

| Change | Saved to project | Live while the set is open |
|---|---|---|
| Part level (`gain_db`, relative to the as-built level) | yes, built into the track volume | yes: `POST /api/live/level` -> `LiveLink.set_levels` |
| Solo / mute | session | yes (existing mix endpoint) |
| Sound alternates | yes | yes (existing) |
| Treatments, sections, lineups, instruments, MIDI | yes | no: rebuild + reopen |
