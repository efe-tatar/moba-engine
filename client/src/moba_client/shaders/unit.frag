#version 330
#include "lighting.glsl"
in vec3 v_world;
in vec3 v_normal;
in vec4 v_color;
out vec4 f_color;

void main() {
    vec3 lit = light(v_color.rgb, v_normal, 1.0);
    vec3 color = mix(lit, v_color.rgb, v_color.a);  // emissive parts ignore lighting
    f_color = vec4(fog(color, v_world), 1.0);
}
