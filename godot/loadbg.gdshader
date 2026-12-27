// The dark background of the loading screen: deep blue-black with a faint moving grid.
shader_type spatial;
render_mode unshaded, cull_disabled, depth_draw_never, depth_test_disabled, blend_mix;
uniform float t = 0.0;
uniform float vis = 1.0;
void vertex() { POSITION = vec4(VERTEX.xy * 2.0, 0.0, 1.0); } // always fills the view
void fragment() {
	vec2 p = UV * 2.0 - 1.0;
	vec3 col = mix(vec3(0.02, 0.03, 0.05), vec3(0.0), length(p) * 0.7);
	vec2 g = abs(fract((UV + vec2(0.0, t * 0.03)) * 18.0) - 0.5);
	col += vec3(0.03, 0.09, 0.14) * smoothstep(0.48, 0.5, max(g.x, g.y)) * (0.4 + 0.3 * sin(t));
	ALBEDO = col; ALPHA = vis;
}
