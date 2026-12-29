#version 330
uniform mat4 u_view_proj;
uniform vec2 u_center;
uniform float u_radius;
uniform float u_height;  // ground level under the decal
in vec2 in_quad;
out vec2 v_quad;

void main() {
    v_quad = in_quad;
    vec2 p = u_center + in_quad * u_radius;
    gl_Position = u_view_proj * vec4(p.x, u_height + 0.02, p.y, 1.0);
}
