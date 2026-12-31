#version 330
// A big flat quad: the sea under and around the map.
uniform mat4 u_view_proj;
uniform float u_water_y;
in vec2 in_pos;
out vec3 v_world;

void main() {
    v_world = vec3(in_pos.x, u_water_y, in_pos.y);
    gl_Position = u_view_proj * vec4(v_world, 1.0);
}
