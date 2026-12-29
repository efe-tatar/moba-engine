#version 330
uniform mat4 u_light_view_proj;
in vec3 in_pos;
in mat4 i_model;

void main() {
    gl_Position = u_light_view_proj * i_model * vec4(in_pos, 1.0);
}
