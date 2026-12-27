"""NOXGUARD: the anticheat of Torn Stars. It runs inside the server and looks at every message before anybody gets it.

What it does
 1. Who are you?   Every headset has to sign a random question with its own secret key. So a ban counts for that headset,
                   and moderator powers are checked here too, not only in the game.
 2. Is it real?    The game tells which key signed it. A changed game cannot be signed with ours.
 3. Is it possible? Speed, teleporting, arm length, hitting somebody far away, messages only the room's host or a moderator
                   may send, broken or giant messages, too many messages.
What it does not do: it cannot look into the headset. A very good hacker can still try things that look possible.

Impossible messages are simply not passed on. Every one gives points, points go away with time, and too many points = out.
Privacy: no names and no internet addresses are written down. Bans know the device code and a scrambled address.
"""
import base64
import collections
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import struct
import time

VERSION = "1.0"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PLAYER, CREATOR, MOD, OWNER = 0, 1, 2, 3

(STATE, PROFILE, PUNCH, TOY, RESET, GRAB, DROP, TEAR, ARM, DOCK, STITCH, HEART_OUT, HEART_IN, DIE, WORLD, POP, PEEL, ROUND, ASK, PROOF,
 STAFF, VOICE, WILD, BIT, LAB, CAM, GLASS, MEDIC, SPIDER, PAINT) = range(30)

#            messages per second (and how many at once), biggest size
LIMITS = {STATE: (260, 400, 80), VOICE: (70, 140, 1400), TOY: (160, 260, 1200), ARM: (120, 200, 400), PROFILE: (4, 12, 6000), PUNCH: (24, 50, 400),
          RESET: (3, 8, 200), GRAB: (15, 40, 800), DROP: (15, 40, 800), TEAR: (8, 24, 300), DOCK: (6, 15, 300), STITCH: (10, 25, 300), HEART_OUT: (5, 12, 300),
          HEART_IN: (5, 12, 300), DIE: (6, 20, 300), WORLD: (8, 20, 16384), POP: (15, 40, 200), PEEL: (10, 25, 300), ROUND: (20, 60, 2000), ASK: (12, 40, 300),
          PROOF: (12, 40, 6000), STAFF: (15, 40, 3000), WILD: (20, 60, 3000), BIT: (30, 80, 1500), LAB: (40, 100, 14000), CAM: (14, 40, 160), GLASS: (20, 60, 400), MEDIC: (10, 30, 200), SPIDER: (26, 70, 900), PAINT: (24, 60, 900)}
HOST_ONLY = {ROUND: {"start", "lobby", "count", "call", "rise", "stop", "end", "time", "roar", "pick", "fix", "caught", "drop"},
             SPIDER: {"all", "vent", "cry"},
             LAB: {"rivals", "contest", "tear", "ball", "kick", "live", "end"}}
NEAR = {PUNCH: 7.0, TEAR: 9.0, HEART_OUT: 7.0, HEART_IN: 7.0, DOCK: 7.0, STITCH: 7.0, PEEL: 7.0, DIE: 12.0, GRAB: 10.0, BIT: 7.0, GLASS: 16.0, MEDIC: 7.0}  # metres to the player it is done to
SPEED = 19.0        # metres per second over two seconds. The fastest honest jump is 8.6, a big monster falling is about 15
ARM = 4.2           # head to hand in metres, the biggest monster with long arms has about 3
JUMPS = (6, 0.12)   # doors, rounds and waking up move you at once: six at a time, a new one every eight seconds


def env(name, normal):
    return os.environ.get(name, normal)


# ---------------------------------------------------------------- keys, signatures and device codes (same as scripts/identity.gd)
def _der(b, at, want):
    if b[at] != want: raise ValueError("der")
    n = b[at + 1]; at += 2
    if n & 0x80:
        k = n & 0x7F
        if k > 3: raise ValueError("der")
        n = int.from_bytes(b[at:at + k], "big"); at += k
    if at + n > len(b): raise ValueError("der")
    return at, at + n


def public_key(pem):
    """(n, e) of a public key, or an error. Only the one exact way of writing it counts, so one key has one device code."""
    pem = pem.strip().replace("\r", "")
    m = re.fullmatch(r"-----BEGIN PUBLIC KEY-----\n([A-Za-z0-9+/=\n]+)\n-----END PUBLIC KEY-----", pem)
    if not m or len(pem) > 1200: raise ValueError("pem")
    raw = base64.b64decode(m.group(1).replace("\n", ""), validate=True); text = base64.b64encode(raw).decode()
    if "\n".join(text[i:i + 64] for i in range(0, len(text), 64)) != m.group(1): raise ValueError("pem")
    a, b = _der(raw, 0, 0x30); c, d = _der(raw, a, 0x30); e, f = _der(raw, d, 0x03)
    g, _ = _der(raw, e + 1, 0x30); i, j = _der(raw, g, 0x02); k, l = _der(raw, j, 0x02)
    n, ex = int.from_bytes(raw[i:j], "big"), int.from_bytes(raw[k:l], "big")
    if b != len(raw) or f != b or not 2040 <= n.bit_length() <= 4096 or ex != 65537: raise ValueError("key")
    return n, ex


def code_of(pem):
    h = hashlib.sha256(pem.strip().replace("\r", "").encode()).digest()[:10]; v = int.from_bytes(h, "big")
    s = "".join(ALPHABET[(v >> (75 - 5 * i)) & 31] for i in range(16)); return "-".join(s[i:i + 4] for i in range(0, 16, 4))


def signed(pem, text, sig):
    try:
        n, e = public_key(pem); size = (n.bit_length() + 7) // 8
        if len(sig) != size: return False
        want = b"\x00\x01" + b"\xff" * (size - 54) + b"\x00" + bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(text.encode()).digest()
        return hmac.compare_digest(pow(int.from_bytes(sig, "big"), e, n).to_bytes(size, "big"), want)
    except (ValueError, IndexError, OverflowError):
        return False


# ---------------------------------------------------------------- reading the game's messages (Godot's var_to_bytes)
class Bad(Exception):
    pass


FLOATS = {5: 2, 7: 4, 9: 3, 11: 6, 12: 4, 14: 4, 15: 4, 16: 6, 17: 9, 18: 12, 19: 16}
INTS = {6: 2, 8: 4, 10: 3, 13: 4}
PACKED = {30: ("i", 1), 31: ("q", 1), 32: ("f", 1), 33: ("d", 1), 35: ("f", 2), 36: ("f", 3), 37: ("f", 4), 38: ("f", 4)}


def read(b, at=0, depth=0, count=None):
    """One value and where the next one starts. Refuses everything strange: objects, endless nesting, numbers that are none."""
    count = count if count is not None else [0]; count[0] += 1
    if depth > 9 or count[0] > 6000: raise Bad("too deep or too much")
    try:
        head, = struct.unpack_from("<I", b, at); at += 4; kind, wide = head & 0xFF, head >> 16 & 1
        if kind == 0: return None, at
        if kind == 1: return struct.unpack_from("<I", b, at)[0] != 0, at + 4
        if kind == 2: return struct.unpack_from("<q" if wide else "<i", b, at)[0], at + (8 if wide else 4)
        if kind == 3:
            v, = struct.unpack_from("<d" if wide else "<f", b, at)
            if not math.isfinite(v): raise Bad("not a number")
            return v, at + (8 if wide else 4)
        if kind in (4, 21):
            n, = struct.unpack_from("<I", b, at); at += 4
            if at + n > len(b): raise Bad("cut off")
            return bytes(b[at:at + n]).decode("utf-8", "replace"), at + n + (-n % 4)
        if kind in FLOATS or kind == 20:
            n = FLOATS.get(kind, 4); wide = wide and kind != 20; v = struct.unpack_from("<%d%s" % (n, "d" if wide else "f"), b, at)
            if not all(map(math.isfinite, v)): raise Bad("not a number")
            return v, at + n * (8 if wide else 4)
        if kind in INTS: return struct.unpack_from("<%di" % INTS[kind], b, at), at + INTS[kind] * 4
        if kind in (27, 28):
            for bit in ((16, 18) if kind == 27 else (16,)): # typed lists say their type first
                t = head >> bit & 3
                if t == 1: at += 4
                elif t: raise Bad("strange list")
            n = struct.unpack_from("<I", b, at)[0] & 0x7FFFFFFF; at += 4
            if n > 5000: raise Bad("too much")
            if kind == 28:
                out = []
                for _ in range(n): v, at = read(b, at, depth + 1, count); out.append(v)
                return out, at
            out = {}
            for _ in range(n):
                k, at = read(b, at, depth + 1, count); v, at = read(b, at, depth + 1, count); out[k if isinstance(k, (str, int, float, bool)) else repr(k)] = v
            return out, at
        if kind == 29:
            n, = struct.unpack_from("<I", b, at); at += 4
            if at + n > len(b): raise Bad("cut off")
            return bytes(b[at:at + n]), at + n + (-n % 4)
        if kind == 34:
            n, = struct.unpack_from("<I", b, at); at += 4; out = []
            if n > 500: raise Bad("too much")
            for _ in range(n):
                k, = struct.unpack_from("<I", b, at); at += 4; out.append(bytes(b[at:at + k]).decode("utf-8", "replace")); at += k + (-k % 4)
            return out, at
        if kind in PACKED:
            f, w = PACKED[kind]
            if wide and f == "f" and kind != 37: f = "d"
            n, = struct.unpack_from("<I", b, at); at += 4; size = struct.calcsize(f) * w * n
            if at + size > len(b): raise Bad("cut off")
            v = struct.unpack_from("<%d%s" % (n * w, f), b, at)
            if f in "fd" and not all(map(math.isfinite, v)): raise Bad("not a number")
            return (list(zip(*[iter(v)] * w)) if w > 1 else list(v)), at + size
    except (struct.error, IndexError, UnicodeError):
        raise Bad("cut off")
    raise Bad("strange value")


# ---------------------------------------------------------------- what is remembered between restarts
class Book:
    """Bans, the newest role cards and the diary. DATA_DIR has to be a folder that stays (on the Raspberry Pi: /var/lib/noxguard)."""
    def __init__(self, folder):
        self.folder = folder; self.bans, self.cards, self.kicks = {}, {}, {}; self.salt = secrets.token_hex(16); self.last = collections.deque(maxlen=60)
        self.total = collections.Counter(); self.started = time.time()
        if folder:
            os.makedirs(folder, exist_ok=True)
            try: d = json.load(open(self.path("noxguard.json"))); self.bans, self.cards, self.salt = d["bans"], d["cards"], d["salt"]
            except (OSError, ValueError, KeyError): pass

    def path(self, name): return os.path.join(self.folder, name)

    def save(self):
        now = time.time(); self.bans = {k: v for k, v in self.bans.items() if v["until"] > now}
        if self.folder:
            tmp = self.path("noxguard.json.new")
            with open(tmp, "w") as f: json.dump({"bans": self.bans, "cards": self.cards, "salt": self.salt}, f)
            os.replace(tmp, self.path("noxguard.json"))

    def note(self, what, who="", why="", room=""):
        e = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what, "who": who, "why": why, "room": room}; self.last.append(e); self.total[what] += 1
        print("noxguard:", what, who, why, flush=True)
        if self.folder:
            p = self.path("diary.log")
            try:
                if os.path.exists(p) and os.path.getsize(p) > 2_000_000: os.replace(p, self.path("diary.old.log"))
                with open(p, "a") as f: f.write(json.dumps(e) + "\n")
            except OSError: pass

    def scramble(self, addr): return "a:" + hmac.new(self.salt.encode(), addr.encode(), "sha256").hexdigest()[:20]

    def banned(self, *who):
        now = time.time(); return max((self.bans[w]["until"] - now for w in who if w and w in self.bans), default=0)

    def ban(self, who, hours, why, by="noxguard"):
        self.bans[who] = {"until": time.time() + hours * 3600, "why": why, "by": by}; self.note("ban", who, f"{why}, {hours:g} h, by {by}"); self.save()

    def unban(self, who):
        ok = self.bans.pop(who, None) is not None
        if ok: self.note("unban", who); self.save()
        return ok


class Guard:
    def __init__(self, owners):
        self.owners = owners; self.mode = env("NOX_MODE", "guard")          # guard: stops cheats. watch: only writes them down
        self.app = env("NOX_APP", "watch")                                   # what happens to a game that is not signed by us: watch or block
        self.certs = {c.strip().lower() for c in env("NOX_CERTS", "").split(",") if c.strip()}
        self.book = Book(env("DATA_DIR", ""))

    # ---- the question at the door
    def question(self): return secrets.token_hex(20)

    def answer(self, d, nonce, addr):
        """(who, "") for a good answer or (None, reason)."""
        pem, app = str(d.get("pem", ""))[:1300], str(d.get("app", ""))[:80]
        try: sig = base64.b64decode(str(d.get("sig", ""))[:1000], validate=True)
        except ValueError: return None, "identity"
        if not signed(pem, f"torntoys-guard|{nonce}|{app}", sig): self.book.note("refused", "", "identity"); return None, "identity"
        w = Watch(code_of(pem), self.book.scramble(addr)); w.app = app; w.role = self.role(w.code, pem, d.get("card"))
        left = self.book.banned(w.code, w.address if w.role < MOD else "")
        if left > 0 and w.role < OWNER: return None, f"banned:{math.ceil(left / 60)}"
        if app == "changed" or (self.certs and re.fullmatch(r"[0-9a-f]{64}", app) and app not in self.certs):
            self.book.note("changed game", w.code)
            if self.app == "block" and w.role < OWNER: return None, "changed"
        return w, ""

    def role(self, code, pem, card):
        if code in self.owners: return OWNER
        try:
            if not isinstance(card, dict) or card.get("code") != code or code_of(str(card["by"])) not in self.owners: return PLAYER
            role, serial = int(card["role"]), int(card["serial"])
            if not signed(str(card["by"]), f"torntoys-card|{code}|{role}|{serial}", base64.b64decode(str(card["sig"]))): return PLAYER
            if serial < self.book.cards.get(code, 0): return PLAYER     # an old card, a newer one took the role away
            if serial > self.book.cards.get(code, 0): self.book.cards[code] = serial; self.book.save()
            return min(max(role, 0), MOD)
        except (KeyError, ValueError, TypeError): return PLAYER

    # ---- every message
    def check(self, room, me, target, body):
        """True: pass it on. False: drop it. A string: the player has to go."""
        w = me.watch
        if w is None: return True                                            # an old version of the game, without NOXGUARD
        why, points = self._look(room, me, w, target, body)
        if not why: return True
        if os.environ.get("NOX_DEBUG"): print(f"  drop kind={body[0]} role={w.role} why={why!r} pts={points}", flush=True)
        now = time.monotonic(); w.points = max(w.points - (now - w.since) * 0.25, 0.0) + points; w.since = now; w.seen[why] += 1
        if w.seen[why] in (1, 10, 100): self.book.note("stopped" if self.mode == "guard" else "saw", w.code, why, room.version)
        if self.mode != "guard": return True
        if w.points >= 14 and w.role < MOD:
            k = self.book.kicks.setdefault(w.code, []); k.append(time.time()); k[:] = [t for t in k if t > time.time() - 86400]
            self.book.note("kick", w.code, why)
            if len(k) >= 3: self.book.ban(w.code, 24, why); self.book.bans[w.address] = {"until": time.time() + 3600, "why": why, "by": "noxguard"}
            return why
        return False

    def _look(self, room, me, w, target, body):
        kind = body[0]
        if kind not in LIMITS: return "unknown message", 4
        rate, most, size = LIMITS[kind]
        if len(body) - 1 > size: return "giant message", 4
        now = time.monotonic(); have, last = w.bucket.get(kind, (most, now)); have = min(have + (now - last) * rate, most)
        if have < 1: w.bucket[kind] = (have, now); return "too many messages", 0.15 if kind in (STATE, VOICE, TOY, ARM) else 0.6
        w.bucket[kind] = (have - 1, now)
        if kind == VOICE: return "", 0
        host = me.id == room.host
        if kind == STATE: return self._moved(room, me, w, body[1:], host, now)
        try:
            d, end = read(body, 1)
            if not isinstance(d, list): raise Bad("not a list")
        except Bad as e: return "broken message", 5
        if kind == WORLD and not host: return "only the host may do that", 5
        if kind in HOST_ONLY and d and d[0] in HOST_ONLY[kind] and not host: return "only the host may do that", 5
        if kind == STAFF and len(d) == 3 and d[0] == "report" and d[1] in room.players and time.time() - getattr(w, "told", 0) > 5:   # a player reported somebody: that goes into the diary
            w.told = time.time(); other = room.players[d[1]].watch; self.book.note("report", other.code if other else "?", str(d[2])[:12], room.version)
        if kind == PAINT and w.role < 1: return "no creator", 3
        if kind == STAFF and w.role < MOD and not (d and d[0] == "report") and not (host and d and d[0] == "out"): return "no moderator", 5
        if kind == STAFF and w.role == OWNER and len(d) == 2 and d[0] == "card" and isinstance(d[1], dict):
            for p in room.players.values():                                  # the owner just made somebody a moderator, or took it back
                if p.watch and p.watch.code == d[1].get("code"): p.watch.role = self.role(p.watch.code, "", d[1])
        if kind == STAFF and d and d[0] in ("kick", "ban") and len(d) == 3: self._staff_ban(room, w, d)
        if kind == STAFF and d and d[0] == "bring" and len(d) == 3 and d[1] in room.players: self._free(room.players[d[1]].watch)
        if kind == ROUND and host and d and d[0] in ("start", "call", "stop", "end", "count"):
            for p in room.players.values(): self._free(p.watch)              # everybody is moved
        if kind in NEAR and d and w.role < OWNER: return self._near(room, me, w, d, kind, host, now)
        return "", 0

    def _staff_ban(self, room, w, d):
        """A moderator's kick or ban counts on the whole server, not only in this room."""
        p = room.players.get(d[1]); minutes = d[2] if isinstance(d[2], (int, float)) else 1
        if p and p.watch and p.watch.role < w.role and d[0] == "ban": self.book.ban(p.watch.code, min(max(minutes, 1), 1440) / 60, "by a moderator", w.code)

    @staticmethod
    def _free(w):
        if w: w.jumps = JUMPS[0]; w.track.clear()

    def _moved(self, room, me, w, b, host, now):
        n = len(b)
        if n == 54:                                                          # a monster, bot or robot
            if b[53] >= 196 and b[53] <= 199 and not host: return "", 0      # everybody moves their own robot in the lab
            return ("", 0) if host else ("only the host may do that", 1)
        if n not in (53, 67): return "broken message", 3
        head, a, c = (tuple(v / 370.0 for v in struct.unpack_from("<3h", b, at)) for at in (4, 18, 32))
        if b[52] & 32 and w.role < MOD: return "invisible", 3
        if b[52] & 1: w.place = head; w.at = now; w.track.clear(); return "", 0        # dead: the body lies around
        far = max(math.dist(head, a), math.dist(head, c))
        if far > ARM and w.role < MOD and w.place is not None and now - w.at > 0.01:
            w.long += 1
            if w.long > 10: return "long arms", 0.12
        else: w.long = 0
        if w.role < MOD and w.place is not None:
            gap, step = now - w.at, math.dist(head, w.place)
            if step > 5.0 + SPEED * min(gap, 3.0):                           # suddenly somewhere else
                w.jumps = min(w.jumps + (now - w.jumped) * JUMPS[1], JUMPS[0]); w.jumped = now; w.jumps -= 1; w.track.clear()
                if w.jumps < 0: w.jumps = 0; w.place, w.at = head, now; return "teleporting", 2.5
            else:
                w.track.append((now, step)); w.way += step
                while w.track and now - w.track[0][0] > 2.0: w.track.popleft()
                if len(w.track) > 20 and now - w.track[0][0] > 1.6 and sum(s for _, s in w.track) / (now - w.track[0][0]) > SPEED:
                    w.place, w.at = head, now; return "too fast", 0.12
        w.place, w.at = head, now; return "", 0

    def _near(self, room, me, w, d, kind, host, now):
        ref = next((v for v in d[:5] if isinstance(v, list) and len(v) == 2 and v[0] == 1), None)
        if ref is None or ref[1] == me.id: return "", 0
        other = room.players.get(ref[1])
        if other is None or other.watch is None or other.watch.place is None or w.place is None: return "", 0
        if kind == DIE and host: return "", 0                                # the host moves the monsters
        if now - w.at > 1.5 or now - other.watch.at > 1.5: return "", 0      # nobody knows where they are now
        return ("hitting from far away", 2) if math.dist(w.place, other.watch.place) > NEAR[kind] else ("", 0)

    # ---- for the owner: from the game, or with the "nox" command on the Raspberry Pi
    def command(self, d, rooms, by):
        do, who = str(d.get("do", "")), str(d.get("who", ""))[:40].upper()
        if do == "ban" and re.fullmatch(r"[A-Z0-9]{4}(-[A-Z0-9]{4}){3}", who):
            if who in self.owners: return {"ok": False, "text": "the owner cannot be banned"}
            self.book.ban(who, min(max(float(d.get("hours", 24)), 0.1), 24 * 365), str(d.get("why", "by hand"))[:60], by)
            for r in list(rooms.values()):
                for p in list(r.players.values()):
                    if p.watch and p.watch.code == who: p.out_with("banned")
            return {"ok": True, "text": "banned " + who}
        if do == "unban": return {"ok": self.book.unban(who if not who.startswith("A:") else who.lower()), "text": who}
        if do == "mode" and d.get("mode") in ("guard", "watch"): self.mode = d["mode"]; self.book.note("mode", by, self.mode); return {"ok": True, "text": self.mode}
        players = [p for r in rooms.values() for p in r.players.values()]
        return {"ok": True, "version": VERSION, "mode": self.mode, "app": self.app, "players": len(players), "rooms": len(rooms), "up": int(time.time() - self.book.started),
                "stopped": self.book.total["stopped"], "kicks": self.book.total["kick"], "bans": [{"who": k, "minutes": math.ceil((v["until"] - time.time()) / 60), "why": v["why"]} for k, v in self.book.bans.items() if v["until"] > time.time()][:40],
                "last": list(self.book.last)[-12:], "list": [{"who": p.watch.code if p.watch else "old version", "role": p.watch.role if p.watch else 0, "app": p.watch.app[:12] if p.watch else "", "points": round(p.watch.points, 1) if p.watch else 0} for p in players][:80]}


class Watch:
    """What NOXGUARD knows about one player while they are here."""
    def __init__(self, code, address):
        self.code, self.address = code, address; self.role, self.app = PLAYER, ""
        self.points, self.since = 0.0, time.monotonic(); self.seen = collections.Counter(); self.bucket = {}
        self.place, self.at = None, 0.0; self.track = collections.deque(); self.way = 0.0; self.jumps, self.jumped = JUMPS[0], time.monotonic(); self.long = 0
