extends Node
## NOXGUARD, the part inside the game. The real guard sits on the server (relay/noxguard.py); this one checks
## whether this copy of the game is original, seals the save file, and answers the server's question at the door.
## Everything here can be wrong without hurting an honest player: "could not check" is never "guilty".

signal checked(id: String, state: String)   # app/save/engine/server: ok, bad, unknown
signal told(news: Dictionary)               # answers for the owner's board

const CERT := "61148c44f4a6528f6187526d0135994eefd750f6b8e6be07b08c75115b18eeea" # SHA-256 of the certificate our APKs are signed with (public)
const MOST_OLD_BUTTONS := 3000 # from saves that were written before there was a seal

var results := { app = "", save = "", engine = "", server = "" }
var server_version := ""
var caught := "" # why the server threw us out

func _mark(id: String, state: String) -> void:
	results[id] = state
	checked.emit(id, state)

# ------------------------------------------------------------------ is this the original game?
## Android checked every file of the game when it was installed, against the signature. So it is enough to know whose signature it is.
func check_app() -> String:
	var s := "unknown"
	if not OS.has_feature("android"):
		s = "pc"
	elif Engine.has_singleton("AndroidRuntime"):
		var act: Object = Engine.get_singleton("AndroidRuntime").getActivity()
		if act:
			var ours: Variant = act.getPackageManager().hasSigningCertificate(act.getPackageName(), CERT.hex_decode(), 1) # 1 = SHA-256
			if ours is bool:
				s = "ok" if ours else "bad"
	_mark("app", "ok" if s == "pc" else s)
	return s

func app_word() -> String:
	match results.app:
		"ok": return CERT if OS.has_feature("android") else "pc"
		"bad": return "changed"
	return "unknown"

# ------------------------------------------------------------------ is the game running normally?
var _t0 := 0
var _w0 := 0.0

func check_engine() -> void:
	var fine: bool = is_equal_approx(Engine.time_scale, 1.0) and Engine.physics_ticks_per_second == ProjectSettings.get_setting("physics/common/physics_ticks_per_second") and not EngineDebugger.is_active()
	_mark("engine", "ok" if fine or OS.has_feature("editor") else "bad")

# ------------------------------------------------------------------ the save file
func _secret() -> String:
	return "" if Identity.public_pem == "" else Identity.key.save_to_string(false).sha256_text()

func seal(text: String) -> String:
	var k := _secret()
	return "" if k == "" else (k + "|torntoys-save|" + text + "|" + k).sha256_text()

func write_save(path: String, d: Dictionary) -> void:
	var text := JSON.stringify(d)
	var f := FileAccess.open(path + ".new", FileAccess.WRITE)
	if f == null: return
	f.store_string(text + "\n" + seal(text) + "\n")
	f.close()
	if FileAccess.file_exists(path): DirAccess.copy_absolute(path, path + ".old")
	DirAccess.rename_absolute(path + ".new", path) # never a half-written file, even if the battery dies

func _read(path: String) -> Dictionary:
	if not FileAccess.file_exists(path): return {}
	var lines := FileAccess.get_file_as_string(path).split("\n")
	var d: Variant = JSON.parse_string(lines[0])
	if not d is Dictionary: return {}
	var s := lines[1].strip_edges() if lines.size() > 1 else ""
	return { d = d, state = "old" if s == "" else ("ok" if s == seal(lines[0]) else "bad") }

## The saved things. If somebody changed the file by hand, the looks and settings stay, but the buttons are gone.
func read_save(path: String) -> Dictionary:
	var e := _read(path)
	if e.is_empty(): e = _read(path + ".old")
	if e.is_empty():
		_mark("save", "ok")
		return {}
	var d: Dictionary = e.d
	match str(e.state):
		"old":
			if d.has("nox"): e.state = "bad" # it had a seal once
			else: d["buttons"] = clampi(int(d.get("buttons", 0)), 0, MOST_OLD_BUTTONS)
	if e.state == "bad":
		d["buttons"] = 0
		if d.get("lab") is Dictionary:
			d.lab["bought"] = []
			d.lab["workers"] = []
	d["nox"] = 1
	_mark("save", "bad" if e.state == "bad" else "ok")
	return d

# ------------------------------------------------------------------ the server
func answer(nonce: String) -> String:
	var app := app_word()
	return JSON.stringify({ t = "id", pem = Identity.public_pem, app = app, card = Identity.card, v = ProjectSettings.get_setting("application/config/version"),
		sig = Marshalls.raw_to_base64(Identity.sign_text("torntoys-guard|%s|%s" % [nonce, app])) })

## Knocks at the server. A free server that sleeps wakes up from this, so joining a room is quick later.
func check_server() -> void:
	var h := HTTPRequest.new()
	h.timeout = 75.0
	h.max_redirects = 0
	h.body_size_limit = 2000
	add_child(h)
	if h.request(Net.url.replace("wss://", "https://").replace("ws://", "http://") + "/guard") != OK:
		_mark("server", "unknown")
		h.queue_free()
		return
	var r: Array = await h.request_completed
	h.queue_free()
	var d: Variant = JSON.parse_string((r[3] as PackedByteArray).get_string_from_utf8()) if r[0] == HTTPRequest.RESULT_SUCCESS and r[1] == 200 else null
	if d is Dictionary and str(d.get("guard", "")) == "noxguard":
		server_version = str(d.get("version", "")).left(8)
		_mark("server", "ok")
	else:
		_mark("server", "unknown")
