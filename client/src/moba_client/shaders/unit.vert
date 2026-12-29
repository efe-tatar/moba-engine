#version 330
uniform mat4 u_view_proj;
in vec3 in_pos;
in vec3 in_normal;
in mat4 i_model;
in vec4 i_color;  // rgb + emissive amount
out vec3 v_world;
out vec3 v_normal;
out vec4 v_color;

void main() {
    vec4 world = i_model * vec4(in_pos, 1.0);
    v_world = world.xyz;
    v_normal = mat3(i_model) * in_normal;
    v_color = i_color;
    gl_Position = u_view_proj * world;
}
