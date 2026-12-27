class_name LoadScreen
extends Node3D
## The first thing you see: NOXGUARD checks the game, then it fades into the workshop.
## It is head-locked (parented to the camera) so it works the same in VR and on a computer.

const LINES := [["app", "nox_app"], ["save", "nox_save"], ["engine", "nox_sys"], ["server", "nox_server"]]
const MIN_TIME := 2.4
const MAX_WAIT := 6.0

var _t := 0.0
var _fade := 1.0
var _done := false
var _eye: ShaderMaterial
var _bg: ShaderMaterial
var _title: Label3D
var _sub: Label3D
var _status: Label3D
var _checks: Array[Label3D] = []

func _label(size: float, y: float, col: Color, align := HORIZONTAL_ALIGNMENT_CENTER) -> Label3D:
	var l := Label3D.new()
	l.pixel_size = size / 64.0
	l.font_size = 64
	l.outline_size = 10
	l.outline_modulate = Color(0, 0, 0, 0.9)
	l.modulate = col
	l.horizontal_alignment = align
	l.no_depth_test = true
	l.render_priority = 20
	l.outline_render_priority = 19
	l.layers = 4 # not in the mirror or on the lab screen
	l.position = Vector3(-0.19 if align == HORIZONTAL_ALIGNMENT_LEFT else 0.0, y, -0.6)
	add_child(l)
	return l

func _quad(shader: String, size: Vector2, at: Vector3) -> ShaderMaterial:
	var m := MeshInstance3D.new()
	var q := QuadMesh.new()
	q.size = size
	m.mesh = q
	m.extra_cull_margin = 100.0
	m.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	m.layers = 4
	m.position = at
	var mat := ShaderMaterial.new()
	mat.shader = load("res://shaders/%s.gdshader" % shader)
	mat.render_priority = 10 if shader == "loadbg" else 15
	m.material_override = mat
	add_child(m)
	return mat

func start(player: Node3D) -> void:
	(player.get("head") as Node3D).add_child(self)
	_bg = _quad("loadbg", Vector2(4, 4), Vector3(0, 0, -0.66))
	_eye = _quad("noxeye", Vector2(0.3, 0.3), Vector3(0, 0.14, -0.6))
	_eye.set_shader_parameter("wake", 0.0)
	_title = _label(0.05, 0.0, Color("e9f6ff"))
	_title.text = "NOXGUARD"
	_sub = _label(0.022, -0.045, Color("ff7a3c"))
	_sub.text = Words.get_text("nox_sub")
	for i in LINES.size():
		_checks.append(_label(0.022, -0.115 - i * 0.05, Color("9fb0c4"), HORIZONTAL_ALIGNMENT_LEFT))
	_status = _label(0.02, -0.34, Color("6fd0a0"))
	# start the checks (save was already read when the game loaded)
	Nox.check_app()
	Nox.check_engine()
	Nox.check_server()

func _process(dt: float) -> void:
	_t += dt
	_eye.set_shader_parameter("t", _t)
	_bg.set_shader_parameter("t", _t)
	_eye.set_shader_parameter("wake", minf(_t / 0.8, 1.0))
	var have := 0
	for i in LINES.size():
		var state: String = Nox.results.get(LINES[i][0], "")
		var mark: String = { ok = "\u2713", bad = "\u2717", unknown = "?", pc = "\u2713" }.get(state, "\u2026")
		var col: Color = { ok = Color("6fd0a0"), pc = Color("6fd0a0"), bad = Color("ff6a5a"), unknown = Color("ffc24a") }.get(state, Color("7f8ba0"))
		_checks[i].text = "%s  %s" % [mark, Words.get_text(LINES[i][1])]
		_checks[i].modulate = Color(col.r, col.g, col.b, _fade)
		if state != "": have += 1
	var waited: bool = Nox.results.get("server", "") != "" or _t > MAX_WAIT
	var ok := have >= 3 and waited and _t > MIN_TIME
	if ok and not _done:
		_done = true
	_status.text = Words.get_text("nox_ready" if _done else "nox_scan")
	_status.modulate = Color(0.44, 0.82, 0.63, _fade) if _done else Color(0.5, 0.57, 0.68, _fade * (0.6 + 0.4 * sin(_t * 4.0)))
	if _done:
		_fade = maxf(_fade - dt * 1.4, 0.0)
	for e: Node in [_title, _sub]:
		(e as Label3D).modulate.a = _fade
	_eye.set_shader_parameter("vis", _fade)
	_bg.set_shader_parameter("vis", _fade)
	if _fade <= 0.0:
		queue_free()
