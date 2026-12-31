#version 330
// Pixel-art sea: waves in three flat colour bands, foam breathing around hulls and rocks,
// a few sun glints on the crests. Lit like the terrain (shadows, lanterns), then fogged.
#include "lighting.glsl"
uniform float u_time;
uniform sampler2D u_shore;  // distance (cells) to the nearest hull or rock
uniform vec2 u_map_size;
in vec3 v_world;
out vec4 f_color;

const float PIXELS = 8.0;  // texels per block, like the terrain textures

float hash(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

void main() {
    vec2 texel = floor(v_world.xz * PIXELS);
    vec2 p = (texel + 0.5) / PIXELS;
    float t = u_time;
    float wave = sin(p.x * 0.9 + t * 0.7 + sin(p.y * 0.45 + t * 0.3) * 2.0)
               + sin(p.y * 1.3 - t * 0.9 + sin(p.x * 0.6 - t * 0.2) * 1.5) * 0.6;
    vec3 albedo = wave > 1.05 ? vec3(0.30, 0.60, 0.68)
                : wave > -0.25 ? vec3(0.14, 0.42, 0.54)
                : vec3(0.10, 0.32, 0.45);

    float shore = texture(u_shore, p / u_map_size).r;
    float reach = 0.22 + 0.10 * sin(t * 1.6 + p.x * 1.7 + p.y * 2.3);
    vec3 foam = vec3(0.86, 0.94, 0.96);
    if (shore < reach) {
        albedo = foam;
    } else if (shore < reach + 0.4 && hash(texel + floor(t * 2.0)) > 0.7) {
        albedo = mix(albedo, foam, 0.55);  // loose bubbles further out
    }

    vec3 up = vec3(0.0, 1.0, 0.0);
    vec3 color = light(to_linear(albedo), up, 1.0, v_world);
    float glint = step(0.992, hash(texel * 0.73 + floor(t * 2.5 + hash(texel) * 9.0)));
    color += u_sun_color * glint * step(0.4, wave) * 1.2 * sun_visibility(v_world, up);
    f_color = vec4(fog(color, v_world), 1.0);
}
