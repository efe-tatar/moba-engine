#version 330
uniform mat4 u_view_proj;
uniform float u_texels_per_unit;
in vec3 in_pos;
in vec3 in_normal;
in vec2 in_uv;       // 0..1 across each face of the unit cube
in mat4 i_model;
in vec4 i_color;     // rgb + emissive amount
in vec2 i_tiles;     // skin tile on every face, skin tile on the front (+x) face; -1 = none
out vec3 v_world;
out vec3 v_normal;
out vec4 v_color;
out vec2 v_tex;      // skin pixel coordinates
flat out float v_tile;

void main() {
    vec4 world = i_model * vec4(in_pos, 1.0);
    v_world = world.xyz;
    v_normal = mat3(i_model) * in_normal;
    v_color = i_color;
    vec3 size = vec3(length(i_model[0].xyz), length(i_model[1].xyz), length(i_model[2].xyz));
    if (in_normal.x > 0.5 && i_tiles.y >= 0.0) {
        v_tile = i_tiles.y;          // the front: one whole tile, stretched (a face)
        v_tex = in_uv * 16.0;
    } else {
        v_tile = i_tiles.x;          // elsewhere: tiled at a fixed pixel size
        vec2 extent = abs(in_normal.x) > 0.5 ? size.zy : abs(in_normal.y) > 0.5 ? size.xz : size.xy;
        v_tex = in_uv * extent * u_texels_per_unit;
    }
    gl_Position = u_view_proj * world;
}
