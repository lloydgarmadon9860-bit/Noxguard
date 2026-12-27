// NOX's eye for the loading screen: a dark lens, a glowing red iris and a line that scans round and round.
shader_type spatial;
render_mode unshaded, cull_disabled, depth_draw_never, depth_test_disabled, blend_mix;
uniform float t = 0.0;
uniform float wake = 1.0;  // 0 just woke (dim), 1 fully awake (bright)
uniform float vis = 1.0;   // fades out at the end
void fragment() {
	vec2 p = UV * 2.0 - 1.0;
	float r = length(p), a = atan(p.y, p.x);
	vec3 red = vec3(1.0, 0.12, 0.08), warm = vec3(1.0, 0.5, 0.1), col = vec3(0.0);
	float al = 0.0;
	float ring = smoothstep(0.03, 0.0, abs(r - 0.92)) + smoothstep(0.02, 0.0, abs(r - 0.82));
	col += red * ring; al = max(al, ring);
	float ticks = smoothstep(0.75, 0.9, fract(a / 6.2831 * 24.0)) * smoothstep(0.03, 0.0, abs(r - 0.87));
	col += warm * ticks; al = max(al, ticks * 0.8);
	float beam = smoothstep(0.12, 0.0, fract((a / 6.2831) - t * 0.5)) * step(r, 0.82) * (0.3 + 0.7 * wake);
	col += red * beam * (1.0 - r * 0.6); al = max(al, beam * 0.7);
	float lens = smoothstep(0.8, 0.74, r);
	col = mix(col, vec3(0.04, 0.0, 0.0), lens * 0.9); al = max(al, lens * 0.85);
	float iris = smoothstep(0.42, 0.3, r), pulse = 0.6 + 0.4 * sin(t * 2.5);
	col = mix(col, red * (0.5 + pulse), iris * wake);
	col = mix(col, vec3(0.9, 0.95, 1.0) * pulse, smoothstep(0.16, 0.1, r) * wake);
	col = mix(col, vec3(0.0), smoothstep(0.1, 0.05, r)); al = max(al, iris);
	float glow = exp(-r * 2.2) * 0.4 * wake;
	col += red * glow; al = max(al, glow);
	ALBEDO = col; ALPHA = clamp(al, 0.0, 1.0) * vis;
}
