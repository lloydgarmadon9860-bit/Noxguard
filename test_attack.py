"""The hacker test: attacks our own server with everything a cheater could try, next to honest players who must not notice anything.
Only for our own server! Without an address it starts a fresh one here. Needs: pip install websockets cryptography
python3 test_attack.py            all attacks against a server on this computer
python3 test_attack.py wss://...  only the harmless ones (door, fake moderator, teleport, far hits), against our live server"""
import asyncio, base64, hashlib, json, math, os, random, struct, subprocess, sys, tempfile, time
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from websockets.asyncio.client import connect
import websockets
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import noxguard as nox
bad = 0
WATCH = []
def check(what, ok):
    global bad; bad += not ok; print("ok  " if ok else "FAIL", what, flush=True)
    if not ok:
        for nm, p in WATCH:
            if p: print(f"       {nm}: closed={p.closed} why={p.why!r} got={len(p.got)} news={[n.get('t') for n in p.news][-3:]}", flush=True)

# ---- what the game writes (Godot's var_to_bytes)
def gd(v):
    p = struct.pack
    if v is None: return p("<I", 0)
    if isinstance(v, bool): return p("<II", 1, v)
    if isinstance(v, int): return p("<Ii", 2, v) if -2**31 <= v < 2**31 else p("<Iq", 2 | 1 << 16, v)
    if isinstance(v, float): return p("<Id", 3 | 1 << 16, v)
    if isinstance(v, str): b = v.encode(); return p("<II", 4, len(b)) + b + b"\0" * (-len(b) % 4)
    if isinstance(v, tuple): return p("<I3f", 9, *v)
    if isinstance(v, bytes): return p("<II", 29, len(v)) + v + b"\0" * (-len(v) % 4)
    if isinstance(v, list): return p("<II", 28, len(v)) + b"".join(map(gd, v))
    if isinstance(v, dict): return p("<II", 27, len(v)) + b"".join(gd(k) + gd(x) for k, x in v.items())
    raise TypeError(v)

class Key:
    def __init__(self):
        self.k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.pem = self.k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode().strip(); self.code = nox.code_of(self.pem)
    def sign(self, text): return base64.b64encode(self.k.sign(text.encode(), padding.PKCS1v15(), hashes.SHA256())).decode()
    def card(self, code, role, serial): return {"code": code, "role": role, "serial": serial, "by": self.pem, "sig": self.sign(f"torntoys-card|{code}|{role}|{serial}")}

class P:
    """One player. Everything that arrives is kept."""
    def __init__(self, url, room, key=None, card=None, **lie): self.url, self.room, self.key, self.card, self.lie = url, room, key or Key(), card, lie; self.got, self.news, self.closed, self.why, self.me, self.pos = [], [], False, "", 0, (0, 0.7, 0)
    async def start(self):
        self.ws = await connect(f"{self.url}/v{self.lie.get('v', 10)}/room/{self.room}", max_size=2**20)
        if self.lie.get("v", 10) >= 10:
            q = json.loads(await asyncio.wait_for(self.ws.recv(), 60)); n = q["nonce"]; app = self.lie.get("app", "pc")
            a = {"t": "id", "pem": self.key.pem, "app": app, "card": self.card or {}, "sig": self.key.sign(f"torntoys-guard|{self.lie.get('nonce', n)}|{app}")}; a.update(self.lie.get("answer", {}))
            if self.lie.get("silent"): await asyncio.sleep(self.lie["silent"])
            else: await self.ws.send(self.lie.get("raw") or json.dumps(a))
        try: h = json.loads(await asyncio.wait_for(self.ws.recv(), 15))
        except websockets.ConnectionClosed: h = {"t": "no", "why": "closed"}
        self.hello = h; self.me = h.get("id", 0); self.why = h.get("why", "")
        if self.me: self.task = asyncio.ensure_future(self.listen())
        return self
    async def listen(self):
        try:
            async for m in self.ws:
                if isinstance(m, str):
                    d = json.loads(m); self.news.append(d)
                    if d.get("t") == "guard" and "why" in d: self.why = d["why"]
                else: self.got.append((struct.unpack_from("<i", m)[0], m[4], m[5:]))
        except websockets.ConnectionClosed: pass
        self.closed = True
    async def raw(self, b):
        try: await self.ws.send(b)
        except websockets.ConnectionClosed: self.closed = True
    async def say(self, kind, data, to=0): await self.raw(struct.pack("<iB", to, kind) + gd(data))
    async def at(self, x, y, z, arm=0.4, flags=0, extra=b"", hand=None):
        xf = lambda a, b, c: struct.pack("<7h", *(max(-32767, min(32767, round(v * 370))) for v in (a, b, c)), 0, 0, 0, 32767)
        self.pos = (x, y, z)
        h = hand or (x + arm, y - 0.2, z)
        await self.raw(struct.pack("<iBI", 0, 0, int(time.monotonic() * 1000) & 0xFFFFFFFF) + xf(x, y, z) + xf(*h) + xf(x - 0.4, y - 0.2, z) + bytes(6) + bytes([flags]) + extra)
    def of(self, who, kind): return [g for g in self.got if g[0] == who and g[1] == kind]
    async def bye(self):
        try: await self.ws.send("bye"); await self.ws.close()
        except Exception: pass

async def beat(players, stop):
    """Real players send their position about 20x a second; here a slow heartbeat is enough to not look offline."""
    while not stop[0]:
        for p in players:
            if p and p.me and not p.closed:
                try: await p.at(*p.pos)
                except Exception: pass
        await asyncio.sleep(2.0)

async def walk(p, seconds, speed=4.0, at=(0, 0.7, 0)): # an honest player runs around
    t = 0
    while t < seconds and not p.closed: await p.at(at[0] + math.sin(t * speed / 2) * 2, at[1] + abs(math.sin(t * 3)), at[2] + math.cos(t * speed / 2) * 2); await asyncio.sleep(0.05); t += 0.05

async def attacks(url, owner, here):
    R = lambda: "HK%05d" % random.randrange(99999); t0 = time.time()
    print("--- at the door")
    a = await P(url, R(), app="pc").start(); check("an honest player comes in", a.me > 0 and a.hello.get("guard")); await a.bye()
    for what, lie in (("a wrong signature", {"answer": {"sig": base64.b64encode(b"x" * 256).decode()}}), ("an old answer (replay)", {"nonce": "00" * 20}), ("somebody else's key", {"answer": {"pem": Key().pem}}), ("no key", {"answer": {"pem": ""}}), ("nonsense", {"raw": "hello"}),
                      ("a list instead of an answer", {"raw": "[1,2]"}), ("the same key written differently", {"answer": {"pem": a.key.pem.replace("\n", "\n\n", 1)}}), ("numbers where text belongs", {"answer": {"pem": 5, "sig": 5, "app": 5, "card": 5}})):
        b = await P(url, R(), key=a.key, **lie).start(); check("refused: " + what, b.me == 0 and b.why == "identity")
    # a weak key: e = 1 or a tiny number would make every signature "right"
    small = "-----BEGIN PUBLIC KEY-----\n" + base64.b64encode(bytes.fromhex("301a300d06092a864886f70d0101010500030900300602010302" + "0101")).decode() + "\n-----END PUBLIC KEY-----"
    b = await P(url, R(), answer={"pem": small, "sig": base64.b64encode(b"\1").decode()}).start(); check("refused: a trick key", b.me == 0)

    print("--- pretending to be somebody")
    room = R(); h = await P(url, room).start(); v = await P(url, room).start(); WATCH[:] = [("h", h), ("v", v)]; _stop = [False]; _hb = asyncio.ensure_future(beat([h, v], _stop)); x = await P(url, room, card=Key().card("x", 2, 5)).start()
    for p in (h, v, x): await p.at(0, 0.7, 0)
    await x.say(nox.STAFF, ["kick", v.me, 60]); await x.say(nox.STAFF, ["bring", v.me, (1.0, 0.0, 1.0)]); await asyncio.sleep(0.5)
    check("a fake moderator is not heard", not v.of(x.me, nox.STAFF) and not h.of(x.me, nox.STAFF))
    await x.say(nox.STAFF, ["report", v.me]); await asyncio.sleep(0.4); check("but everybody may report", len(h.of(x.me, nox.STAFF)) == 1); await x.bye()
    k = Key(); fake = Key().card(k.code, 2, 9**9); x = await P(url, room, key=k, card=fake).start(); await x.say(nox.STAFF, ["freeze", v.me, True]); await asyncio.sleep(0.4)
    check("a home-made moderator card is worth nothing", not v.of(x.me, nox.STAFF)); await x.bye()
    x = await P(url, room).start(); await x.at(0, 0.7, 0, flags=32); await asyncio.sleep(0.3); check("nobody can make themselves invisible", not v.of(x.me, nox.STATE))
    for what, kind, d in (("start rounds", nox.ROUND, ["start", "monster", 5, "patches", 5, "night"]), ("change the world", nox.WORLD, [{"kids": 1}])):
        await x.say(kind, d)
    await asyncio.sleep(0.4); check("only the host may start rounds or change the world", not v.of(x.me, nox.ROUND) and not v.of(x.me, nox.WORLD))
    await x.raw(struct.pack("<iB", 0, 0) + bytes(53) + bytes([251])); await asyncio.sleep(0.3); check("only the host moves monsters", not v.of(x.me, nox.STATE)); await x.bye()

    print("--- moving")
    x = await P(url, room).start(); await x.at(0, 0.7, 0); seen = 0
    for i in range(40):
        await x.at((i % 2) * 40.0 - 20, 0.7, 5); await asyncio.sleep(0.05)
        if x.closed or x.why: break
    await asyncio.sleep(0.6); check("teleporting all the time: thrown out", x.why == "teleporting" and len(v.of(x.me, nox.STATE)) < 14); check("the others hear about it", any(n.get("t") == "guard" and n.get("id") == x.me for n in v.news))
    if here:
        x = await P(url, room).start(); px = -80.0
        for i in range(300):
            px += 30 * 0.05; px = px if px < 80 else -80 + 0 * (px := -80.0); await x.at(px, 0.7, 3); await asyncio.sleep(0.05)
            if x.closed or x.why: break
        await asyncio.sleep(0.6); check("speed hack (30 m/s): thrown out", x.why in ("too fast", "teleporting"))
        x = await P(url, room).start()
        for i in range(260):
            await x.at(0, 0.7, 3, hand=(9.0, 0.7, 3)); await asyncio.sleep(0.03)
            if x.closed or x.why: break
        await asyncio.sleep(0.6); check("nine-metre arms: thrown out", x.why == "long arms")

    print("--- hitting from far away")
    x = await P(url, room).start(); await x.at(30, 0.7, -30); await v.at(0, 0.7, 0); await h.at(0, 0.7, 1); await asyncio.sleep(0.2)
    await x.say(nox.PUNCH, [[1, v.me], 1, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0]); await x.say(nox.DIE, [[1, v.me], "neck", 5]); await asyncio.sleep(0.4)
    check("punching and killing somebody 40 metres away does nothing", not v.of(x.me, nox.PUNCH) and not v.of(x.me, nox.DIE)); await x.bye()
    x = await P(url, room).start(); await x.at(0.8, 0.7, 0); await v.at(0, 0.7, 0); await asyncio.sleep(0.2); await x.say(nox.PUNCH, [[1, v.me], 1, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0]); await asyncio.sleep(0.4)
    check("a real punch from close arrives", len(v.of(x.me, nox.PUNCH)) == 1); await x.bye()

    print("--- moderators, real ones")
    if owner:
        o = await P(url, room, key=owner).start(); m = await P(url, room).start(); await asyncio.sleep(0.2)
        await m.say(nox.STAFF, ["freeze", v.me, True]); await asyncio.sleep(0.3); before = len(v.of(m.me, nox.STAFF)); serial = int(time.time() * 1000)
        await o.say(nox.STAFF, ["card", owner.card(m.key.code, 2, serial)], m.me); await asyncio.sleep(0.3); await m.say(nox.STAFF, ["freeze", v.me, True]); await asyncio.sleep(0.4)
        check("a new moderator works right away", before == 0 and len(v.of(m.me, nox.STAFF)) == 1)
        await o.say(nox.STAFF, ["card", owner.card(m.key.code, 0, serial + 5)], m.me); await asyncio.sleep(0.3); await m.say(nox.STAFF, ["freeze", v.me, False]); await asyncio.sleep(0.4)
        check("and loses it right away", len(v.of(m.me, nox.STAFF)) == 1); await m.bye()
        m = await P(url, room, key=m.key, card=owner.card(m.key.code, 2, serial)).start(); await m.say(nox.STAFF, ["freeze", v.me, True]); await asyncio.sleep(0.4)
        check("an old moderator card cannot be used again", not v.of(m.me, nox.STAFF)); await m.bye()
        z = await P(url, room).start(); await o.ws.send(json.dumps({"nox": {"do": "ban", "who": z.key.code, "hours": 1, "why": "test"}})); await asyncio.sleep(0.9)
        z2 = await P(url, room, key=z.key).start(); check("the owner's ban counts at the door, too", z.closed and z2.why.startswith("banned"))
        await o.ws.send(json.dumps({"nox": {"do": "unban", "who": z.key.code}})); await asyncio.sleep(0.3); z2 = await P(url, room, key=z.key).start(); check("and can be taken back", z2.me > 0); await z2.bye(); await o.bye()
        x = await P(url, room).start(); await x.ws.send(json.dumps({"nox": {"do": "status"}})); await asyncio.sleep(0.3); check("nobody else can give NOXGUARD orders", not any(n.get("t") == "nox" for n in x.news)); await x.bye()

    if here:
        print("--- broken things")
        deep = struct.pack("<II", 28, 1) * 3000 + struct.pack("<I", 0); bomb = struct.pack("<II", 28, 0x7FFFFFFF); obj = struct.pack("<II", 28, 1) + struct.pack("<II", 24, 5) + b"Hello\0\0\0"; nan = struct.pack("<II", 28, 1) + struct.pack("<I3f", 9, math.nan, 0, 0); cut = gd(["hello", 5])[:-3]
        for what, b in (("endless nesting", deep), ("a list of two billion things", bomb), ("a hidden object", obj), ("numbers that are none", nan), ("cut-off messages", cut), ("no message at all", b"\xff\xff\xff\xff")):
            x = await P(url, room).start(); await x.raw(struct.pack("<iB", 0, nox.GRAB) + b); await asyncio.sleep(0.25); check("dropped: " + what, not v.of(x.me, nox.GRAB)); await x.bye()
        x = await P(url, room).start(); await x.raw(struct.pack("<iB", 0, 77) + gd([1])); await x.raw(struct.pack("<iB", 0, nox.PUNCH) + gd(["x" * 9000])); await asyncio.sleep(0.3); check("dropped: unknown and giant messages", len([g for g in v.got if g[0] == x.me]) == 0); await x.bye()
        rng = random.Random(4); x = await P(url, room).start(); n = 0
        for i in range(1500):
            if x.closed or x.why: n += 1; x = await P(url, room).start()
            await x.raw(struct.pack("<i", rng.choice((0, v.me, 99, -5))) + bytes(rng.randrange(256) for _ in range(rng.randrange(1, 90))))
        await asyncio.sleep(0.5); check(f"1500 random messages: the server still runs (threw out {n} times)", (await P(url, R()).start()).me > 0); await x.bye()
        x = await P(url, room).start(); s = time.time()
        for i in range(4000):
            if x.closed or x.why: break
            await x.say(nox.GRAB, [0, "x"])
        await asyncio.sleep(0.6); check("flooding: thrown out", bool(x.closed or x.why) and len(v.of(x.me, nox.GRAB)) < 200)

        print("--- honest players next to all that")
        w = [asyncio.ensure_future(walk(p, 6, 7.0, (i * 3, 0.7, 0))) for i, p in enumerate((h, v))]; n0 = len(v.of(h.me, nox.STATE)); await asyncio.gather(*w); await asyncio.sleep(0.3)
        check("nobody noticed anything", not h.closed and not v.closed and len(v.of(h.me, nox.STATE)) - n0 > 110)
        for i in range(6): await h.at(i * 9.0, 0.7, 0); await asyncio.sleep(0.4)      # doors, rounds, waking up again
        await asyncio.sleep(0.3); check("normal jumps through doors are fine", not h.closed and h.why == "")

        print("--- cheating again and again")
        k = Key(); times = 0
        for r in range(4):
            x = await P(url, room, key=k).start()
            if not x.me: break
            times += 1
            for i in range(6): await x.say(nox.STAFF, ["kick", v.me, 60])
            await asyncio.sleep(0.7)
        check("the third time NOXGUARD bans for a day", times == 3 and x.why.startswith("banned"))
        y = await P(url, room).start(); check("a new key from the same place does not help for an hour", y.why.startswith("banned"))
        s = await P(url, R(), silent=11).start(); check("somebody who never answers does not block the door", s.me == 0)
    old = await P(url, "OLD%04d" % random.randrange(9999), v=9).start(); check("older versions of the game still work", old.me > 0); await old.bye()
    _stop[0] = True; _hb.cancel()
    await h.bye(); await v.bye(); print(f"--- {time.time() - t0:.0f} s, failed: {bad}")

if len(sys.argv) > 1: asyncio.run(attacks(sys.argv[1], None, False))
else:
    owner = Key(); d = tempfile.mkdtemp()
    srv = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py")], env={**os.environ, "PORT": "8198", "OWNERS": owner.code, "DATA_DIR": d}, stdout=open(d + "/out.txt", "w"), stderr=subprocess.STDOUT)
    try: time.sleep(1.2); asyncio.run(attacks("ws://127.0.0.1:8198", owner, True))
    finally:
        srv.kill(); t = open(d + "/out.txt").read(); print("server errors:", t.count("Traceback")); print(t[t.find("Traceback"):][:1500] if "Traceback" in t else "")
        names = open(d + "/diary.log").read(); print("diary lines:", names.count("\n"), "- internet addresses in it:", names.count("127.0.0.1") + open(d + "/noxguard.json").read().count("127.0.0.1"))
sys.exit(bad)
