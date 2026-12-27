# NOXGUARD

A small, fast **anticheat for online VR games made in Godot**. It was built for the game *Torn Stars*,
but the server part works for any game that uses a simple WebSocket relay to pass messages between players.

It has three parts:

1. **The server guard** (`noxguard.py`) — looks at every message *before* anyone else gets it, and drops the
   impossible ones. It runs inside the relay (`server.py`), so cheats are stopped on the server, where a hacked
   game cannot lie its way around them.
2. **The game side** (`godot/noxguard.gd`) — checks the game is the original app, seals the save file, answers the
   server's question at the door, and pings the server.
3. **A loading screen** (`godot/loadscreen.gd`) — shows the player that the game is protected.

> **Be honest about what an anticheat can do:** it cannot look *inside* a headset, and no anticheat stops everything.
> A good hacker can still try things that *look* possible, or make a new key after a ban. NOXGUARD stops the tricks listed
> below on the server. In our tests honest players were never caught by mistake, but it has not been used by many real
> players yet. Start with `NOX_MODE=watch` in a new game and read the diary before you let it kick people.

## What it stops

- **At the door:** every headset signs a random question with its own secret key. So a ban sticks to the *headset*,
  not a name, and moderator powers are checked on the server too. A changed or unsigned game can be watched or blocked.
- **Impossible actions, dropped:** moving too fast, teleporting (real door-jumps are allowed), stretched arms,
  hitting someone far away, doing things only the room's host or a moderator may do, and broken / giant / too-many
  messages. Points add up; too many = kicked; three kicks = a 24-hour ban.
- **Owner tools:** ban / unban / status / mode, from inside the game or the `nox` command.
- **Privacy:** it never writes down names or internet addresses — only device codes and a scrambled address for bans.

## Run the server

```bash
pip install -r requirements.txt
OWNERS=ABCD-EFGH-IJKL-MNOP DATA_DIR=./data PORT=8080 python3 server.py
```

- `OWNERS` — device codes that are the owner (comma-separated). Leave empty for none.
- `DATA_DIR` — a folder to keep bans in. Leave empty to keep them only in memory.
- `NOX_MODE` — `guard` (default, stops cheats) or `watch` (only writes them down).
- `NOX_APP` — what to do with a game that is not signed the right way: `watch` (default) or `block`.
- `NOX_SOCKET` — a path; then the `nox` command can talk to this server.

See **[raspberrypi.md](raspberrypi.md)** for running it for real on a Raspberry Pi (one service + the `nox` command).

## Test it (attack your own server)

```bash
pip install websockets cryptography
python3 test_attack.py            # throws every trick at a server it starts itself
python3 test_attack.py wss://your-server   # only the harmless checks, against a live server
python3 test_server.py            # checks the plain relay (rooms, public rooms, host leaving)
```

`test_attack.py` tries forged keys, replayed answers, fake moderator cards, invisibility, teleport / speed / long-arm
hacks, far-away hits, message bombs, flooding and repeat cheating — next to honest players who must not notice anything.

## Put it in your own game

It is not copy-and-play yet: it knows the messages of *Torn Stars*. For another game you change two things.

**On the server** (`noxguard.py`): the list of messages and their numbers at the top, `LIMITS` (how many and how big),
`HOST_ONLY`, `NEAR`, the speeds, and `_moved` (how a position message looks). The door, bans, signatures, diary and the
`nox` command stay as they are.

**In the game** (the files in `godot/` are from Torn Stars, as an example):

| File | What it does |
|---|---|
| `identity.gd` | Makes the headset's secret key and its device code, and signs things. Autoload `Identity`. |
| `noxguard.gd` | Checks the app, seals the save file, answers the server. Autoload `Nox`. Put your own certificate in `CERT`. |
| `loadscreen.gd`, `*.gdshader`, `boot.png` | The loading screen. |

The door works like this: the server sends the text `{"t":"check","nonce":"..."}`, and the game sends back `Nox.answer(nonce)`.
Then the server says `{"t":"hello", ...}`, or `{"t":"no","why":"..."}` if you may not come in.

## Licence

MIT — see [LICENSE](LICENSE).
