"""Checks the relay: rooms, public rooms, limits and what happens when the host leaves. Run: python3 test_server.py [ws://host]"""
import asyncio, json, os, random, struct, subprocess, sys
import websockets
from websockets.asyncio.client import connect

bad = 0
def check(what, ok):
    global bad; bad += not ok; print("ok  " if ok else "FAIL", what)

async def js(ws):
    while True:
        m = await asyncio.wait_for(ws.recv(), 5)
        if isinstance(m, str): return json.loads(m)
async def raw(ws):
    while True:
        m = await asyncio.wait_for(ws.recv(), 5)
        if not isinstance(m, str): return struct.unpack_from("<i", m)[0], m[4:]

async def main(url):
    T, O = "T%05d" % random.randrange(99999), "O%05d" % random.randrange(99999)
    a = await connect(url + "/v1/room/" + T); ha = await js(a)
    b = await connect(url + "/v1/room/" + T); hb = await js(b)
    c = await connect(url + "/v1/room/" + T); hc = await js(c)
    check("first player is the host", ha["id"] == ha["host"] == hb["host"] == hc["host"])
    check("newcomers see who is there", hc["peers"] == [ha["id"], hb["id"]])
    await js(a); await js(a); await js(b)
    await a.send(struct.pack("<i", 0) + b"\x01hello")
    check("everyone else gets a message", await raw(b) == (ha["id"], b"\x01hello") and await raw(c) == (ha["id"], b"\x01hello"))
    await b.send(struct.pack("<i", hc["id"]) + b"\x01psst")
    check("a private message arrives", await raw(c) == (hb["id"], b"\x01psst"))
    await a.send("bye")
    lb, lc = await js(b), await js(c)
    check("the next player takes over", lb == lc == {"t": "leave", "id": ha["id"], "host": hb["id"]})
    n = await connect(url + "/v2/room/" + T); hn = await js(n)
    check("other game versions get their own room", hn["peers"] == []); await n.close()
    d = await connect(url + "/v1/room/" + O); hd = await js(d)
    check("other codes are other rooms", hd["peers"] == [])
    for code in ("ab", "TOOLONGCODE", "X;Y"):
        w = await connect(url + "/v1/room/" + code)
        ok = (await js(w))["t"] == "no"
        check("bad code is refused: " + code, ok)
    p = [await connect(url + "/v1/public") for _ in range(9)]
    h = [await js(x) for x in p]
    check("public rooms fill up to 8", len({x["code"] for x in h[:8]}) == 1 and h[8]["code"] != h[0]["code"] and h[0]["public"])
    for w in p: await w.send("bye")
    await asyncio.sleep(1.5)
    f = [await connect(url + "/v9/room/" + T) for _ in range(9)]; hf = [await js(x) for x in f]
    check("the ninth player hears that the room is full", hf[8] == {"t": "no", "why": "room full"} and hf[7]["t"] == "hello")
    for w in [b, c, d] + f[:8]: await w.send("bye")
    print("failed:", bad); sys.exit(bad)

if len(sys.argv) > 1:
    asyncio.run(main(sys.argv[1]))
else:
    srv = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py")], env={**os.environ, "PORT": "8199"})
    try:
        import time; time.sleep(1.2); asyncio.run(main("ws://127.0.0.1:8199"))
    finally: srv.kill()
