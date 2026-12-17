"""Per-musician join links and what each person may do on the stage screen.

Who may do what is a band decision, so it lives in band.json (shared through git): performers[i].access =
{"role": "viewer"|"player"|"conductor", "can": {perm: bool}}. The join tokens are secrets, so they live in
out/access.json, which stays on this Mac like out/show-remote.json. The Mac running the app (loopback) is the host
and can always do everything; this module only decides for people who joined over the network.
"""
import hmac
import json
import os
import secrets
import time

PERMS = [
    ("view", "See the stage screen"),
    ("section", "Jump to a section"),
    ("transport", "Next / back / stop"),
    ("song", "Change song"),
    ("mute", "Mute and unmute own backing"),
    ("instruments", "Switch own instruments"),
    ("loops", "Record and toggle own loops"),
    ("layout", "Edit own layout"),
]
PERM_IDS = [p for p, _ in PERMS]
ROLES = {
    "viewer": {"view"},
    "player": {"view", "mute", "instruments", "loops", "layout"},
    "conductor": set(PERM_IDS),
}
DEFAULT_ROLE = "player"
GUEST = {"view", "section", "transport", "song", "mute", "loops", "layout"}   # the shared Show key (the old phone link) keeps what it always had; per-person links are the way to restrict


def check_access(a):
    """Shape check for performers[i].access; raises ValueError."""
    if not isinstance(a, dict): raise ValueError("access must be an object")
    if a.get("role", DEFAULT_ROLE) not in ROLES: raise ValueError(f"role must be one of {sorted(ROLES)}")
    can = a.get("can", {})
    if not isinstance(can, dict) or any(k not in PERM_IDS or not isinstance(v, bool) for k, v in can.items()):
        raise ValueError("can must map permission ids to true/false")


def role_of(perf):
    return ((perf or {}).get("access") or {}).get("role", DEFAULT_ROLE)


def effective(perf):
    """The set of permission ids this performer has: the role's preset, then per-person overrides."""
    a = (perf or {}).get("access") or {}
    perms = set(ROLES.get(a.get("role", DEFAULT_ROLE), ROLES[DEFAULT_ROLE]))
    for k, v in (a.get("can") or {}).items():
        if k in PERM_IDS: (perms.add if v else perms.discard)(k)
    return perms


# ---- tokens (out/access.json)
def load(path):
    try:
        with open(path, encoding="utf-8") as f: d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("members"), dict): return d
    except (OSError, ValueError):
        pass
    return {"schema": 1, "members": {}}


def _save(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def issue(path, who):
    """A fresh link for `who` (the old one stops working)."""
    d = load(path)
    d["members"][who] = {"token": secrets.token_urlsafe(9), "created": int(time.time()), "revoked": False}
    _save(path, d)
    return d["members"][who]["token"]


def revoke(path, who):
    d = load(path)
    m = d["members"].get(who)
    if m: m["revoked"] = True; _save(path, d)
    return bool(m)


def state(path, who):
    """'none' | 'active' | 'revoked'"""
    m = load(path)["members"].get(who)
    return "none" if not m else "revoked" if m.get("revoked") else "active"


def token_of(path, who):
    m = load(path)["members"].get(who)
    return m["token"] if m and not m.get("revoked") else None


def find(path, token):
    """The performer id this token belongs to, or None. Compares every token in constant time."""
    if not token: return None
    hit = None
    for who, m in load(path)["members"].items():
        if not m.get("revoked") and hmac.compare_digest(str(m.get("token", "")).encode(), token.encode()): hit = who
    return hit
