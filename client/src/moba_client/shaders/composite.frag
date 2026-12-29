#version 330
// HDR scene + bloom -> tone mapping, colour grading, vignette, sRGB output.
uniform sampler2D u_scene;
uniform sampler2D u_bloom;
uniform float u_bloom_strength;
uniform float u_exposure;
in vec2 v_uv;
out vec4 f_color;

vec3 aces(vec3 x) {
    return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
}

void main() {
    vec3 c = texture(u_scene, v_uv).rgb + texture(u_bloom, v_uv).rgb * u_bloom_strength;
    c = aces(c * u_exposure);
    float luma = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = mix(vec3(luma), c, 1.04);                                   // a touch more saturated
    c *= mix(vec3(0.94, 0.98, 1.08), vec3(1.05, 1.0, 0.93), smoothstep(0.05, 0.6, luma));
    vec2 d = v_uv - 0.5;
    c *= 1.0 - dot(d, d) * 0.75;                                    // vignette
    f_color = vec4(pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2)), 1.0);
}
