#version 330
uniform mat4 u_view_proj;
in vec3 in_pos;
in vec2 in_uv;
in vec3 in_normal;
in float in_ao;
out vec3 v_world;
out vec2 v_uv;
out vec3 v_normal;
out float v_ao;

void main() {
    v_world = in_pos;
    v_uv = in_uv;
    v_normal = in_normal;
    v_ao = in_ao;
    gl_Position = u_view_proj * vec4(in_pos, 1.0);
}
