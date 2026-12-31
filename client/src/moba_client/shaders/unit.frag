#version 330
#include "lighting.glsl"
uniform float u_emissive_boost;
uniform sampler2D u_skins;
in vec3 v_world;
in vec3 v_normal;
in vec4 v_color;
in vec2 v_tex;
flat in float v_tile;
out vec4 f_color;

void main() {
    vec3 base = v_color.rgb;
    if (v_tile >= 0.0) {
        ivec2 texel = ivec2(int(v_tile) * 16, 0) + ivec2(mod(floor(v_tex), 16.0));
        vec4 skin = texelFetch(u_skins, texel, 0);
        base = skin.a > 0.75 ? skin.rgb : base * skin.rgb;  // painted, or tinting the colour
    }
    vec3 albedo = to_linear(base);
    vec3 lit = light(albedo, v_normal, 1.0, v_world);
    vec3 color = mix(lit, albedo * u_emissive_boost, v_color.a);  // emissive parts glow (bloom)
    f_color = vec4(fog(color, v_world), 1.0);
}
