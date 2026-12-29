#version 330
#include "lighting.glsl"
uniform float u_emissive_boost;
in vec3 v_world;
in vec3 v_normal;
in vec4 v_color;
out vec4 f_color;

void main() {
    vec3 albedo = to_linear(v_color.rgb);
    vec3 lit = light(albedo, v_normal, 1.0, v_world);
    vec3 color = mix(lit, albedo * u_emissive_boost, v_color.a);  // emissive parts glow (bloom)
    f_color = vec4(fog(color, v_world), 1.0);
}
