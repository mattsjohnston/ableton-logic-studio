"""A virtual MIDI keyboard ("LLS Typing") the app can play into Ableton Live.

Used by the song editor's musical typing: notes typed in the browser are sent here and Live plays them on the
selected part's track, so you hear the real instrument. Talks to macOS CoreMIDI directly through ctypes, so
there is nothing to install. macOS only; elsewhere `available()` is False and `send` does nothing.

Live lists the port once it exists; turn its "Track" switch on once in Live > Settings > Link, Tempo & MIDI.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import sys
import threading

PORT_NAME = "LLS Typing"
_UTF8 = 0x08000100
UNIQUE_ID = 0x4C4C5354   # "LLST"

_lock = threading.Lock()
_state: dict = {"tried": False, "ok": False, "cm": None, "endpoint": None, "error": None}


def _load():
    cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    cm = ctypes.CDLL(ctypes.util.find_library("CoreMIDI"))
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cm.MIDIClientCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    cm.MIDISourceCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    cm.MIDIPacketListInit.restype = ctypes.c_void_p
    cm.MIDIPacketListInit.argtypes = [ctypes.c_void_p]
    cm.MIDIPacketListAdd.restype = ctypes.c_void_p
    cm.MIDIPacketListAdd.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_ulong, ctypes.c_char_p]
    cm.MIDIReceived.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    libc = ctypes.CDLL(None)
    libc.mach_absolute_time.restype = ctypes.c_uint64
    cm._now = libc.mach_absolute_time
    cm.MIDIObjectSetIntegerProperty.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int32]
    return cf, cm


def start() -> bool:
    """Create the virtual source (once). True when it exists."""
    with _lock:
        if _state["tried"]: return _state["ok"]
        _state["tried"] = True
        if sys.platform != "darwin":
            _state["error"] = "virtual MIDI needs macOS"; return False
        try:
            cf, cm = _load()
            name = cf.CFStringCreateWithCString(None, PORT_NAME.encode(), _UTF8)
            client, endpoint = ctypes.c_uint32(), ctypes.c_uint32()
            err = cm.MIDIClientCreate(name, None, None, ctypes.byref(client))
            if err: raise OSError(f"MIDIClientCreate {err}")
            err = cm.MIDISourceCreate(client, name, ctypes.byref(endpoint))
            if err: raise OSError(f"MIDISourceCreate {err}")
            # a fixed unique id, so Live recognises the same port every time the app restarts (a fresh random id each launch can leave Live wired to the old one)
            cm.MIDIObjectSetIntegerProperty(endpoint, ctypes.c_void_p.in_dll(cm, "kMIDIPropertyUniqueID"), UNIQUE_ID)
            _state.update(ok=True, cm=cm, endpoint=endpoint.value)
        except Exception as e:   # noqa: BLE001 - report, never crash the UI over a keyboard
            _state["error"] = str(e)
        return _state["ok"]


def available() -> bool:
    return start()


def error() -> str | None:
    return _state["error"]


def send(data: bytes) -> bool:
    """Send one MIDI message (e.g. bytes([0x90, 60, 100]))."""
    if not start(): return False
    cm = _state["cm"]
    buf = ctypes.create_string_buffer(512)
    pkt = cm.MIDIPacketListInit(buf)
    # stamp with the real host time, like hardware does: a timestamp of 0 ("now") gets the port's activity light blinking in Live
    # but its tracks can ignore the message as stale
    pkt = cm.MIDIPacketListAdd(buf, 512, pkt, cm._now(), len(data), bytes(data))
    if not pkt: return False
    return cm.MIDIReceived(_state["endpoint"], buf) == 0


def note(on: bool, pitch: int, vel: int = 100, channel: int = 0) -> bool:
    return send(bytes([(0x90 if on else 0x80) | (channel & 15), pitch & 127, (vel if on else 0) & 127]))


def cc(controller: int, value: int, channel: int = 0) -> bool:
    return send(bytes([0xB0 | (channel & 15), controller & 127, value & 127]))


def bend(value: int, channel: int = 0) -> bool:
    """value: 0..16383, 8192 = centre."""
    value = max(0, min(16383, int(value)))
    return send(bytes([0xE0 | (channel & 15), value & 127, (value >> 7) & 127]))


def all_off(channel: int = 0) -> bool:
    return cc(123, 0, channel) and cc(64, 0, channel) and bend(8192, channel)
