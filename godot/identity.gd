extends Node
## Who is who, without passwords (the same idea as in Corebreak).
##
## Every headset makes its own secret key the first time the game starts, and the key never leaves it.
## The public half gives the DEVICE CODE (ABCD-EFGH-IJKL-MNOP) shown on the computer in the game.
##  - OWNER: the device codes in data/creators.json. Knowing the code does not help anybody else,
##    because the game also asks for proof that you hold its secret key.
##  - MODERATOR: a role card signed with the owner's key for one device code. It cannot be faked,
##    changed or used on another headset. Only the owner can hand one out or take it back.

enum Role { PLAYER, CREATOR, MOD, OWNER }

const KEY_PATH := "user://identity.key"
const CARD_PATH := "user://role_card.json"
const GRANTS_PATH := "user://granted_roles.json"
const CREATORS_PATH := "res://data/creators.json"
const SERVER_OWNERS := "user://owners.json"
const ALPHABET := "ABCDEFGHJKLMNPQRSTUVWXYZ23456789" # 32 signs, no I, O, 0 or 1

signal changed

var crypto := Crypto.new()
var key: CryptoKey
var public_pem := ""
var code := ""
var owners: Array = []
var card := {}   # my role card: {code, role, serial, by, sig}
var grants := {} # owner only: device code -> {role, serial, name, card}
var role := Role.PLAYER
var _maker: Thread

func _ready() -> void:
	owners = _read(CREATORS_PATH).get("creators", [])
	for c: Variant in _read(SERVER_OWNERS).get("owners", []):
		if not str(c) in owners:
			owners.append(str(c))
	card = _read(CARD_PATH)
	grants = _read(GRANTS_PATH)
	key = CryptoKey.new()
	if FileAccess.file_exists(KEY_PATH) and key.load(KEY_PATH) == OK:
		_use(key)
	else:
		# Making a key takes a moment, so it happens in the background.
		_maker = Thread.new()
		_maker.start(func() -> CryptoKey: return Crypto.new().generate_rsa(2048))
		while _maker.is_alive():
			await get_tree().process_frame
		var k: CryptoKey = _maker.wait_to_finish()
		_maker = null
		k.save(KEY_PATH)
		_use(k)

func _exit_tree() -> void:
	if _maker:
		_maker.wait_to_finish()

func _use(k: CryptoKey) -> void:
	key = k
	public_pem = k.save_to_string(true).strip_edges()
	code = code_of(public_pem)
	refresh()

func _read(path: String) -> Dictionary:
	if not FileAccess.file_exists(path):
		return {}
	var d: Variant = JSON.parse_string(FileAccess.get_file_as_string(path))
	return d if d is Dictionary else {}

func _write(path: String, d: Dictionary) -> void:
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f:
		f.store_string(JSON.stringify(d))

## The device code of a public key: 80 bits of its SHA-256.
static func code_of(pem: String) -> String:
	var h := pem.strip_edges().replace("\r", "").sha256_buffer()
	var out := ""
	var acc := 0
	var bits := 0
	for i in 10:
		acc = (acc << 8) | h[i]
		bits += 8
		while bits >= 5:
			bits -= 5
			out += ALPHABET[(acc >> bits) & 31]
			acc &= (1 << bits) - 1
	return "%s-%s-%s-%s" % [out.substr(0, 4), out.substr(4, 4), out.substr(8, 4), out.substr(12, 4)]

func sign_text(text: String) -> PackedByteArray:
	return crypto.sign(HashingContext.HASH_SHA256, text.sha256_buffer(), key)

func verify_text(text: String, sig: PackedByteArray, pem: String) -> bool:
	if sig.is_empty() or pem.length() > 2000 or not pem.begins_with("-----BEGIN PUBLIC KEY-----"):
		return false
	var k := CryptoKey.new()
	if k.load_from_string(pem, true) != OK:
		return false
	return crypto.verify(HashingContext.HASH_SHA256, text.sha256_buffer(), sig, k)

static func _card_text(c: Dictionary) -> String:
	return "torntoys-card|%s|%d|%d" % [str(c.get("code", "")), int(c.get("role", 0)), int(c.get("serial", 0))]

func _good_card(c: Dictionary, for_code: String) -> bool:
	return str(c.get("code", "")) == for_code and owners.has(code_of(str(c.get("by", "")))) \
		and verify_text(_card_text(c), Marshalls.base64_to_raw(str(c.get("sig", ""))), str(c.get("by", "")))

## The game's own server also knows the owner's code, so a new owner needs no new APK.
func owners_from_server(list: Variant) -> void:
	if not list is Array:
		return
	var fresh := false
	for c: Variant in list.slice(0, 8):
		if str(c).length() == 19 and not str(c) in owners:
			owners.append(str(c))
			fresh = true
	if fresh:
		_write(SERVER_OWNERS, { owners = owners })
		refresh()

## The role of another headset that has proved it holds the key for this public half.
func role_of(pem: String, c: Dictionary) -> int:
	var id := code_of(pem)
	if owners.has(id):
		return Role.OWNER
	return clampi(int(c.get("role", 0)), 0, Role.MOD) if _good_card(c, id) else Role.PLAYER

static func proof_text(room: String, player: int, nonce: String) -> String:
	return "torntoys-proof|%s|%d|%s" % [room, player, nonce]

func new_nonce() -> String:
	return crypto.generate_random_bytes(18).hex_encode()

func is_owner() -> bool:
	return owners.has(code)

func refresh() -> void:
	role = Role.OWNER if is_owner() else (clampi(int(card.get("role", 0)), 0, Role.MOD) if _good_card(card, code) else Role.PLAYER)
	changed.emit()

## Owner: make a signed role card for another headset.
func grant(for_code: String, new_role: int, who: String) -> Dictionary:
	if not is_owner():
		return {}
	var c := { code = for_code, role = clampi(new_role, 0, Role.MOD), serial = int(Time.get_unix_time_from_system() * 1000.0), by = public_pem }
	c["sig"] = Marshalls.raw_to_base64(sign_text(_card_text(c)))
	grants[for_code] = { role = c.role, serial = c.serial, name = who, card = c }
	_write(GRANTS_PATH, grants)
	return c

## A card arrived from the owner. Only a newer one counts, so an old card cannot be put back.
func take_card(c: Dictionary) -> bool:
	if not _good_card(c, code) or int(c.get("serial", 0)) <= int(card.get("serial", 0)):
		return false
	card = c
	_write(CARD_PATH, card)
	refresh()
	return true
