#version 330
uniform sampler2D u_texture;
uniform int u_hdr;  // 1: the texture holds linear HDR light (a 3D portrait): tone map it
in vec2 v_uv;
in vec2 v_local;
in vec4 v_color;
in float v_sweep;  // > 0: keep only the last part of a clockwise turn from the top (cooldowns)
out vec4 f_color;

vec3 aces(vec3 x) {
    return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
}

void main() {
    if (v_sweep > 0.0) {
        vec2 d = v_local - 0.5;
        float turn = fract(atan(d.x, -d.y) / 6.2831853 + 1.0);
        if (turn < 1.0 - v_sweep) discard;
    }
    vec4 t = texture(u_texture, v_uv);
    if (u_hdr == 1) {
        t.rgb = pow(aces(t.rgb * 1.1), vec3(1.0 / 2.2));
    }
    f_color = t * v_color;
}
