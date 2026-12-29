#version 330
#include "lighting.glsl"
uniform sampler2D u_atlas;
in vec3 v_world;
in vec2 v_uv;
in vec3 v_normal;
in float v_ao;
out vec4 f_color;

void main() {
    vec3 albedo = to_linear(texture(u_atlas, v_uv).rgb);
    f_color = vec4(fog(light(albedo, v_normal, v_ao, v_world), v_world), 1.0);
}
