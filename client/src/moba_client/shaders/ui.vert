#version 330
// Screen-space quads, in pixels (origin top-left), textured from the UI atlas or a portrait.
uniform vec2 u_screen;
in vec2 in_corner;   // 0..1
in vec4 i_rect;      // x, y, width, height
in vec4 i_uv;        // u0, v0, u1, v1
in vec4 i_color;
in float i_sweep;
out vec2 v_uv;
out vec2 v_local;
out vec4 v_color;
out float v_sweep;

void main() {
    vec2 p = i_rect.xy + in_corner * i_rect.zw;
    v_uv = mix(i_uv.xy, i_uv.zw, in_corner);
    v_local = in_corner;
    v_color = i_color;
    v_sweep = i_sweep;
    gl_Position = vec4(p.x / u_screen.x * 2.0 - 1.0, 1.0 - p.y / u_screen.y * 2.0, 0.0, 1.0);
}
