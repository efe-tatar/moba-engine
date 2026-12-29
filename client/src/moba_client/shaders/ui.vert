#version 330
// Screen-space rectangles, in pixels (origin top-left).
uniform vec2 u_screen;
in vec2 in_corner;   // 0..1
in vec4 i_rect;      // x, y, width, height
in vec4 i_color;
out vec4 v_color;

void main() {
    vec2 p = i_rect.xy + in_corner * i_rect.zw;
    v_color = i_color;
    gl_Position = vec4(p.x / u_screen.x * 2.0 - 1.0, 1.0 - p.y / u_screen.y * 2.0, 0.0, 1.0);
}
