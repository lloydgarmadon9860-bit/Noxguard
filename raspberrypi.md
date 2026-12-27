# Running the Torn Stars server (with NOXGUARD) on your Raspberry Pi 5

The game plays on the headsets. The server only passes messages between friends and runs **NOXGUARD**, the anticheat.
A Raspberry Pi 5 with 2–8 GB is plenty (a full room of 8 players is a tiny bit of work for it).

## What you need
- A Raspberry Pi 5 with Raspberry Pi OS and the internet.
- These files from the game, copied to the Pi into one folder, e.g. `~/torntoys`: `server.py`, `noxguard.py`, `requirements.txt`, `nox`.

## Set it up once (copy–paste into the Pi's terminal)
```bash
cd ~/torntoys
sudo apt update && sudo apt install -y python3-pip
pip3 install --break-system-packages 'websockets>=13,<17'
sudo mkdir -p /var/lib/noxguard && sudo chown $USER /var/lib/noxguard   # the bans are kept here
```

Tell it who the owner is (your headset's device code, the one the game shows you on the computer):
```bash
echo 'OWNERS=XXXX-XXXX-XXXX-XXXX' > ~/torntoys/.env     # put your real code here
```

## Start it so it runs all the time (even after a reboot)
Make a service:
```bash
sudo tee /etc/systemd/system/torntoys.service >/dev/null <<SERVICE
[Unit]
Description=Torn Stars server with NOXGUARD
After=network.target
[Service]
User=$USER
WorkingDirectory=$HOME/torntoys
EnvironmentFile=$HOME/torntoys/.env
Environment=PORT=8080 DATA_DIR=/var/lib/noxguard NOX_SOCKET=/run/noxguard/nox.sock
RuntimeDirectory=noxguard
ExecStart=/usr/bin/python3 $HOME/torntoys/server.py
Restart=always
[Install]
WantedBy=multi-user.target
SERVICE
sudo systemctl enable --now torntoys
```
Check it: `systemctl status torntoys` (should say **active (running)**) and `curl localhost:8080/guard` (should say `noxguard`).

## Let friends reach it over the internet
The Pi is at home, so you need one address the game can use. The easiest safe way is a free Cloudflare Tunnel:
```bash
# install cloudflared from https://pkg.cloudflare.com , then:
cloudflared tunnel --url http://localhost:8080
```
It prints an address like `https://something.trycloudflare.com`. Your game address is that, with `wss://` instead of `https://`.

**Good to know:** this free quick address is only for trying it out. It changes every time cloudflared starts again.
For an address that stays you need a free Cloudflare account and your own domain name. An adult should help with that,
because it opens a door from the internet to a computer in your home.

## Point the game at your Pi
Two ways:
- **No new game needed:** while your current free server still runs, tell it to send everyone to the Pi. Set `MOVED_TO=wss://your-address` on the old server, and it waves everyone over.
- **In the game:** change `SERVER` in `scripts/net.gd` to your address and build a new APK.

## The `nox` command (only on the Pi)
```bash
./nox status                 # how many players, how many cheats stopped, who is banned
./nox ban ABCD-EFGH-IJKL-MNOP 24 "why"   # ban a headset for 24 hours
./nox unban ABCD-EFGH-IJKL-MNOP
./nox watch                  # only write cheats down, do not kick (to test)
./nox guard                  # back to normal: stop cheats
```
You can also do all of this from inside the game, because your headset is the owner.

## Privacy
NOXGUARD never writes down names or internet addresses. It only keeps device codes (the ABCD-EFGH… ones) and a scrambled address for bans.
