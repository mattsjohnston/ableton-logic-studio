"""Per-musician join links and permissions. Run: python -m unittest tests.test_access"""
import json, os, shutil, sys, tempfile, threading, unittest, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lls import access as AC, live_engine as LE, live_osc  # noqa: E402
from lls import lineup as LU  # noqa: E402
from lls.ui import server  # noqa: E402
from tests.test_live_engine import FakeLive, free_port, setup_song  # noqa: E402


class Model(unittest.TestCase):
    def test_roles_and_overrides(self):
        self.assertEqual(AC.effective({}), AC.ROLES["player"])                        # no access block = player
        self.assertEqual(AC.effective({"access": {"role": "viewer"}}), {"view"})
        self.assertEqual(AC.effective({"access": {"role": "conductor"}}), set(AC.PERM_IDS))
        p = {"access": {"role": "player", "can": {"section": True, "layout": False}}}
        self.assertEqual(AC.effective(p), {"view", "mute", "instruments", "loops", "section"})

    def test_validation(self):
        AC.check_access({"role": "player", "can": {"song": True}})
        for bad in ({"role": "boss"}, {"can": {"nope": True}}, {"can": {"song": "yes"}}, []):
            with self.assertRaises(ValueError): AC.check_access(bad)

    def test_tokens(self):
        d = tempfile.mkdtemp(); path = os.path.join(d, "out", "access.json")
        try:
            self.assertEqual(AC.state(path, "matt"), "none")
            t1 = AC.issue(path, "matt")
            self.assertEqual((AC.find(path, t1), AC.state(path, "matt")), ("matt", "active"))
            t2 = AC.issue(path, "matt")                                              # rotating kills the old link
            self.assertIsNone(AC.find(path, t1)); self.assertEqual(AC.find(path, t2), "matt")
            AC.revoke(path, "matt")
            self.assertIsNone(AC.find(path, t2)); self.assertEqual(AC.state(path, "matt"), "revoked")
            self.assertIsNone(AC.find(path, "")); self.assertIsNone(AC.find(path, "x" * 12))
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")           # secrets: owner only
        finally: shutil.rmtree(d, ignore_errors=True)


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._lu = sys.modules.get("lls.lineup"); sys.modules["lls.lineup"] = LU
        cls.tmp = tempfile.mkdtemp(prefix="lls-access-")
        setup_song(cls.tmp)
        song = LU.load_song(os.path.join(cls.tmp, "songs", "tiny-song")); band = LU.load_band(os.path.join(cls.tmp, "band.json"))
        tracks, cls.by_part = LE.expected_tracks(song, band, "live")
        cls.reply = free_port()
        cls.fake = FakeLive(cls.reply, scenes=LE.expected_scenes(song), tracks=tracks)
        cls.link = LE.LiveLink(factory=lambda: live_osc.Live(timeout=0.4, port=cls.fake.port, reply_port=cls.reply))
        cls.srv = server.make_server(cls.tmp, 0, quiet=True, open_cmd=["true"], live_link=cls.link,
                                     remote_port=0, remote_host="127.0.0.1", remote_cfg={"key": "secret-key-123", "on": False})
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.req("PUT", "/api/band", cls.edit_band(cls))
        cls.req("POST", "/api/show/remote", {"on": True})
        cls.lan = f"http://127.0.0.1:{cls.srv.RequestHandlerClass.show['remote_srv'].server_address[1]}"

    def edit_band(cls):
        b = json.load(open(os.path.join(cls.tmp, "band.json")))
        if not any(p["id"] == "sam" for p in b["performers"]): b["performers"].append({"id": "sam", "name": "Sam", "roles": ["keys"], "rigs": []})
        for p in b["performers"]:
            p["access"] = {"role": "conductor"} if p["id"] == "matt" else {"role": "player"}
        return b

    @classmethod
    def tearDownClass(cls):
        server.set_remote(cls.srv.RequestHandlerClass, False)
        cls.srv.shutdown(); cls.srv.server_close(); cls.link.close(); cls.fake.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if cls._lu is None: sys.modules.pop("lls.lineup", None)
        else: sys.modules["lls.lineup"] = cls._lu

    @classmethod
    def req(cls, method, path, body=None, base=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if data else {}; h.update(headers or {})
        r = urllib.request.Request((base or cls.base) + path, data=data, method=method, headers=h)
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k): return None
        try:
            with urllib.request.build_opener(NoRedirect).open(r, timeout=20) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if resp.headers.get_content_type() == "application/json" else raw)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302): return e.code, {"location": e.headers.get("Location"), "cookie": e.headers.get("Set-Cookie")}
            return e.code, json.loads(e.read() or b"{}")

    def perfs(self): return [p["id"] for p in json.load(open(os.path.join(self.tmp, "band.json")))["performers"]]

    def mklink(self, who):
        self.assertEqual(self.req("POST", f"/api/access/{who}/link", {"action": "create"})[0], 200)
        _, j = self.req("GET", "/api/access")
        person = next(p for p in j["people"] if p["id"] == who)
        self.assertEqual(person["link"], "active")
        return person["urls"][0].rsplit("/join/", 1)[1] if person["urls"] else AC.token_of(os.path.join(self.tmp, "out", "access.json"), who)

    def as_member(self, tok): return {"Cookie": f"lls_member={tok}"}

    def test_join_sets_cookie_and_identity(self):
        tok = self.mklink("matt")
        st, r = self.req("GET", "/join/" + tok, base=self.lan)
        self.assertEqual(st, 302); self.assertEqual(r["location"], "/stage"); self.assertIn("lls_member=" + tok, r["cookie"])
        # Lax, not Strict: a join link opened from another app (Messages, Notes) is a cross-site navigation, and browsers drop
        # Strict cookies on the redirect that follows, so /stage would answer "This link is missing its key".
        self.assertIn("SameSite=Lax", r["cookie"]); self.assertNotIn("Strict", r["cookie"])
        st, me = self.req("GET", "/api/stage/me", base=self.lan, headers=self.as_member(tok))
        self.assertEqual((st, me["who"], me["role"], me["host"]), (200, "matt", "conductor", False))
        self.assertEqual(self.req("GET", "/join/not-a-token", base=self.lan)[0], 403)
        self.assertEqual(self.req("GET", "/api/stage/me")[1]["host"], True)             # the laptop itself is the host

    def test_permissions_are_enforced_server_side(self):
        other = next(p for p in self.perfs() if p != "matt")
        pt, mt = self.mklink(other), self.mklink("matt")
        pl, cond = self.as_member(pt), self.as_member(mt)
        self.assertEqual(self.req("GET", "/api/stage/song?slug=tiny-song", base=self.lan, headers=pl)[0], 200)   # may view
        for path, body in (("/api/show/fire", {"scene": 0}), ("/api/show/go", {}), ("/api/show/stop", {}), ("/api/show/open", {"i": 0})):
            st, r = self.req("POST", path, body, base=self.lan, headers=pl)
            self.assertEqual(st, 403, path); self.assertIn("permission", r["error"])
        self.assertNotEqual(self.req("POST", "/api/show/stop", {}, base=self.lan, headers=cond)[0], 403)   # conductor is allowed through
        self.assertEqual(self.req("POST", "/api/show/remote", {"on": False}, base=self.lan, headers=cond)[0], 403)   # host-only
        self.assertEqual(self.req("GET", "/api/access", base=self.lan, headers=cond)[0], 404)             # not even routed on the LAN

    def test_players_can_only_save_their_own_layout(self):
        other = next(p for p in self.perfs() if p != "matt")
        tok = self.mklink(other)
        doc = lambda who: {"schema": 1, "performers": {who: {"views": [{"id": "v1", "name": "Mine", "wide": [{"id": "a", "type": "section", "x": 0, "y": 0, "w": 4, "h": 3}]}]}}}
        self.assertEqual(self.req("PUT", "/api/stage/layouts", doc(other), base=self.lan, headers=self.as_member(tok))[0], 200)
        self.assertEqual(self.req("PUT", "/api/stage/layouts", doc("matt"), base=self.lan, headers=self.as_member(tok))[0], 400)   # nothing of theirs in it
        saved = self.req("GET", "/api/stage/layouts")[1]["performers"]
        self.assertIn(other, saved); self.assertNotIn("matt", saved)

    def test_revoked_and_rotated_links_stop_working(self):
        who = self.perfs()[0]
        old = self.mklink(who)
        new = self.mklink(who)                                                              # re-issue replaces it
        self.assertEqual(self.req("GET", "/api/stage/me", base=self.lan, headers=self.as_member(old))[0], 403)
        self.assertEqual(self.req("GET", "/api/stage/me", base=self.lan, headers=self.as_member(new))[0], 200)
        self.req("POST", f"/api/access/{who}/link", {"action": "revoke"})
        self.assertEqual(self.req("GET", "/api/stage/me", base=self.lan, headers=self.as_member(new))[0], 403)
        self.assertEqual(self.req("GET", "/join/" + new, base=self.lan)[0], 403)

    def test_shared_key_keeps_the_old_phone_remote_rights_but_not_instruments(self):
        ck = {"Cookie": "lls_show=secret-key-123"}
        _, me = self.req("GET", "/api/stage/me", base=self.lan, headers=ck)
        self.assertTrue(me["guest"]); self.assertIn("layout", me["perms"]); self.assertIn("section", me["perms"]); self.assertNotIn("instruments", me["perms"])
        doc = {"schema": 1, "performers": {"zed": {"views": [{"id": "v", "name": "V", "wide": [{"id": "a", "type": "section", "x": 0, "y": 0, "w": 4, "h": 3}]}]}}}
        self.assertEqual(self.req("PUT", "/api/stage/layouts", doc, base=self.lan, headers=ck)[0], 200)
        self.assertEqual(self.req("PUT", "/api/stage/layouts", {"performers": {}}, base=self.lan, headers=ck)[0], 400)   # an empty save can't wipe the file
        self.assertIn("zed", self.req("GET", "/api/stage/layouts")[1]["performers"])

    def test_band_rejects_bad_access(self):
        b = self.edit_band()
        b["performers"][0]["access"] = {"role": "boss"}
        self.assertEqual(self.req("PUT", "/api/band", b)[0], 400)

    def test_zones_are_validated(self):
        def band(zones):
            b = self.edit_band(); b["performers"][0].setdefault("rigs", [{"id": "r1", "kind": "keys"}])[0]["zones"] = zones
            return b
        good = [{"id": "low", "name": "Low", "lo": 0, "hi": 59}, {"id": "high", "name": "High", "lo": 60, "hi": 127}]
        self.assertEqual(self.req("PUT", "/api/band", band(good))[0], 200)
        for bad in ([{"id": "a", "lo": 70, "hi": 60}], [{"id": "a", "lo": -1, "hi": 5}], [{"id": "a", "lo": 0, "hi": 128}],
                    [{"id": "Bad Id", "lo": 0, "hi": 5}], [good[0], good[0]], "zones", [{"id": "z%d" % i, "lo": 0, "hi": 1} for i in range(9)]):
            self.assertEqual(self.req("PUT", "/api/band", band(bad))[0], 400, bad)

    def test_whole_app_over_tailscale_serve_only_for_listed_logins(self):
        host = {"Host": "mac.tail1234.ts.net"}
        self.assertEqual(self.req("GET", "/api/songs", headers=host)[0], 403)                                  # no login header
        self.assertEqual(self.req("GET", "/api/songs", headers={**host, "Tailscale-User-Login": "a@x.com"})[0], 403)   # not on the list
        os.makedirs(os.path.join(self.tmp, "out"), exist_ok=True)
        json.dump({"logins": ["Me@X.com"]}, open(os.path.join(self.tmp, "out", "tailnet.json"), "w"))
        self.assertEqual(self.req("GET", "/api/songs", headers={**host, "Tailscale-User-Login": "me@x.com"})[0], 200)
        self.assertEqual(self.req("GET", "/api/songs", headers={"Host": "evil.example.com", "Tailscale-User-Login": "me@x.com"})[0], 403)

    def test_tokens_never_reach_band_json(self):
        self.mklink(self.perfs()[0])
        self.assertNotIn("token", open(os.path.join(self.tmp, "band.json")).read())


if __name__ == "__main__":
    unittest.main()
