#version 330
#include "lighting.glsl"
in vec3 v_world;
in vec3 v_normal;
in vec3 v_color;
out vec4 f_color;

void main() {
    f_color = vec4(fog(light(v_color, v_normal, 1.0), v_world), 1.0);
}
