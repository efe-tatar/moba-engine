#version 330
// Keeps only what is brighter than the threshold: the source of the bloom.
uniform sampler2D u_scene;
uniform float u_threshold;
in vec2 v_uv;
out vec4 f_color;

void main() {
    vec3 c = texture(u_scene, v_uv).rgb;
    float peak = max(c.r, max(c.g, c.b));
    float keep = max(peak - u_threshold, 0.0) / max(peak, 1e-4);
    f_color = vec4(c * keep, 1.0);
}
