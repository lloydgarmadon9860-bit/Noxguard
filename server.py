"""Torn Stars relay: passes messages between the players of a room. The game itself runs on the headsets.

  wss://<host>/v<N>/room/<CODE>  join (or open) the room with that code. N: version of the game, versions do not mix
  wss://<host>/v<N>/public       join a public room with a free place, or open a new one

Binary frames, little endian:  player -> relay: int32 target, payload  (0 = everyone else)
                               relay -> player: int32 from,   payload
Text frames (relay -> player): {"t":"hello","id","host","peers","code","public"}, {"t":"join","id"},
                               {"t":"leave","id","host"}   (host = who runs the room from now on)
Version 10 and newer: before "hello" the relay asks {"t":"check","nonce"} and the game answers {"t":"id","pem","sig","app","card"} (see noxguard.py).
Refusals: {"t":"no","why"}. Thrown out by the anticheat: {"t":"guard","why"}, the others get {"t":"guard","id"}.
No names and no addresses are written down.
"""
import asyncio
import contextlib
import json
import os
import random
import re
import struct
import time

import websockets
from websockets.asyncio.server import serve

import noxguard

MAX_PLAYERS = 8
MAX_ROOMS = 300
MAX_PER_ADDRESS = 16
MAX_MESSAGE = 16384
BYTES_PER_SECOND = 60000
MESSAGES_PER_SECOND = 300
MOVED_TO = os.environ.get("MOVED_TO", "")  # wss://... : sends every player on to the new server
OWNERS = [c.strip() for c in os.environ.get("OWNERS", "").split(",") if c.strip()]  # device codes of the owner
GUARDED = 10  # from this version of the game on NOXGUARD asks who you are
guard = noxguard.Guard(OWNERS)
SILENT = 12  # seconds without any message, while others are there: the headset is off or offline
HOT = (0, 21)  # first payload byte of position updates and voices: these may be dropped for a slow player


class Player:
    def __init__(self, ws, pid):
        self.ws, self.id = ws, pid
        self.out = asyncio.Queue()
        self.heard = time.monotonic()
        self.watch = None  # what NOXGUARD knows about this player

    def out_with(self, why):
        self.send(json.dumps({"t": "guard", "why": why}))
        asyncio.get_running_loop().call_later(0.4, lambda: asyncio.ensure_future(self.ws.close(1008, "noxguard: " + why)))

    def send(self, data, hot=False):
        if self.out.qsize() > (40 if hot else 600):
            if not hot:  # hopelessly behind
                asyncio.ensure_future(self.ws.close(1013, "too slow"))
            return
        self.out.put_nowait(data)

    async def writer(self):
        with contextlib.suppress(websockets.ConnectionClosed):
            while True:
                await self.ws.send(await self.out.get())


class Room:
    def __init__(self, code, public, version):
        self.code, self.public, self.version = code, public, version
        self.key = version + ":" + code
        self.players: dict[int, Player] = {}
        self.next_id = 1

    @property
    def host(self):
        return min(self.players) if self.players else 0

    def tell(self, obj, skip=0):
        text = json.dumps(obj)
        for p in self.players.values():
            if p.id != skip:
                p.send(text)


rooms: dict[str, Room] = {}
addresses: dict[str, int] = {}


def find_room(path):
    """The room for a path, or a (code, reason) refusal."""
    v = re.match(r"/v(\d{1,3})/", path)
    if not v:
        return 1008, "bad code"
    v = v.group(1)
    if path == f"/v{v}/public":
        free = [r for r in rooms.values() if r.public and r.version == v and 0 < len(r.players) < MAX_PLAYERS]
        if free:
            return max(free, key=lambda r: len(r.players))
        code, public = "PUB-%05d" % random.randrange(100000), True
    else:
        m = re.fullmatch(r"/v\d{1,3}/room/([A-Z0-9]{3,8})", path)
        if not m:
            return 1008, "bad code"
        code, public = m.group(1), False
    key = v + ":" + code
    room = rooms.get(key)
    if room is None:
        if len(rooms) >= MAX_ROOMS:
            return 1013, "server full"
        room = rooms[key] = Room(code, public, v)
    if len(room.players) >= MAX_PLAYERS:
        return 1013, "room full"
    return room


async def handler(ws):
    if MOVED_TO:
        await ws.send(json.dumps({"t": "moved", "url": MOVED_TO}))
        await ws.close(1000, "")
        return
    path = ws.request.path.split("?")[0]
    addr = (ws.request.headers.get("X-Forwarded-For") or str(ws.remote_address[0])).split(",")[0].strip()
    if addresses.get(addr, 0) >= MAX_PER_ADDRESS:
        await ws.send(json.dumps({"t": "no", "why": "full: too many players from one address"}))
        await ws.close(1013, "too many players from here")
        return
    watch = None
    version = re.match(r"/v(\d{1,3})/", path)
    if version and int(version.group(1)) >= GUARDED:
        watch, why = await ask(ws, addr)
        if watch is None:
            await ws.send(json.dumps({"t": "no", "why": why}))
            await ws.close(1008, why)
            return
    room = find_room(path)
    if isinstance(room, tuple):
        await ws.send(json.dumps({"t": "no", "why": room[1]}))
        await ws.close(*room)
        return
    addresses[addr] = addresses.get(addr, 0) + 1
    me = Player(ws, room.next_id)
    me.watch = watch
    room.next_id += 1
    others = sorted(room.players)
    room.players[me.id] = me
    writer = asyncio.ensure_future(me.writer())
    me.send(json.dumps({"t": "hello", "id": me.id, "host": room.host, "peers": others, "code": room.code, "public": room.public, "owners": OWNERS, "guard": noxguard.VERSION}))
    room.tell({"t": "join", "id": me.id}, skip=me.id)
    try:
        with contextlib.suppress(websockets.ConnectionClosed):
            reader = asyncio.ensure_future(forward(ws, room, me))
            alone = True
            while not (await asyncio.wait({reader}, timeout=2))[0]:
                if len(room.players) < 2:
                    alone = True
                elif alone:  # somebody just came: now this player should start talking
                    alone, me.heard = False, time.monotonic()
                elif time.monotonic() - me.heard > SILENT:
                    reader.cancel()
                    ws.transport.abort()
                    break
            else:
                reader.result()
    finally:
        writer.cancel()
        room.players.pop(me.id, None)
        addresses[addr] -= 1
        if addresses[addr] <= 0:
            addresses.pop(addr, None)
        if room.players:
            room.tell({"t": "leave", "id": me.id, "host": room.host})
        elif rooms.get(room.key) is room:
            del rooms[room.key]


async def ask(ws, addr):
    """Who is at the door? The answer has to come within ten seconds."""
    nonce = guard.question()
    await ws.send(json.dumps({"t": "check", "nonce": nonce}))
    try:
        d = json.loads(await asyncio.wait_for(ws.recv(), 10))
        return guard.answer(d if isinstance(d, dict) else {}, nonce, addr)
    except (asyncio.TimeoutError, ValueError, TypeError, websockets.ConnectionClosed):
        return None, "identity"


async def forward(ws, room, me):
    head = struct.pack("<i", me.id)
    second, size, count = 0.0, 0, 0
    async for msg in ws:
        if msg == "bye":  # leaves on purpose: tell the others right away
            return
        if isinstance(msg, str):
            if me.watch and me.watch.role == noxguard.OWNER and len(msg) < 400 and msg.startswith('{"nox"'):
                with contextlib.suppress(ValueError, TypeError, AttributeError):  # the owner asks from inside the game
                    me.send(json.dumps({"t": "nox", "is": guard.command(json.loads(msg)["nox"], rooms, me.watch.code)}))
            continue
        if len(msg) < 5:
            continue
        now = me.heard = time.monotonic()
        if now - second > 1.0:
            second, size, count = now, 0, 0
        size += len(msg)
        count += 1
        if size > BYTES_PER_SECOND or count > MESSAGES_PER_SECOND:
            if size > BYTES_PER_SECOND * 4 or count > MESSAGES_PER_SECOND * 4:
                await ws.close(1008, "too much data")
                return
            if msg[4] in HOT:
                continue
        target = struct.unpack_from("<i", msg)[0]
        fine = guard.check(room, me, target, msg[4:])
        if fine is not True:
            if fine:  # enough is enough
                room.tell({"t": "guard", "id": me.id}, skip=me.id)
                me.out_with(fine)
                await asyncio.sleep(0.5)
                return
            continue
        data, hot = head + msg[4:], msg[4] in HOT
        if target == 0:
            for p in room.players.values():
                if p is not me:
                    p.send(data, hot)
        elif target in room.players and target != me.id:
            room.players[target].send(data, hot)


async def health(connection, request):
    if request.path in ("/", "/health"):
        return connection.respond(200, "torn toys relay ok\n")
    if request.path == "/guard":  # the loading screen asks this. It also wakes a sleeping server
        return connection.respond(200, json.dumps({"guard": "noxguard", "version": noxguard.VERSION, "mode": guard.mode}) + "\n")
    return None


async def desk(reader, writer):
    """For the "nox" command, only from this computer itself."""
    with contextlib.suppress(Exception):
        d = json.loads(await asyncio.wait_for(reader.readline(), 5))
        writer.write((json.dumps(guard.command(d, rooms, "nox command")) + "\n").encode())
        await writer.drain()
    writer.close()


async def main():
    port = int(os.environ.get("PORT", "8080"))
    async with serve(handler, "0.0.0.0", port, process_request=health, max_size=MAX_MESSAGE, ping_interval=6, ping_timeout=9, close_timeout=1, compression=None):
        sock = os.environ.get("NOX_SOCKET", "")
        if sock:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(sock)
            await asyncio.start_unix_server(desk, sock)
            os.chmod(sock, 0o660)
        print(f"Torn Stars relay on port {port}, NOXGUARD {noxguard.VERSION} ({guard.mode})", flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
