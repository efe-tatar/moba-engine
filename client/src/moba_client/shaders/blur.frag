#version 330
// One direction of a separable Gaussian blur.
uniform sampler2D u_source;
uniform vec2 u_step;  // one texel along the blur direction
in vec2 v_uv;
out vec4 f_color;

void main() {
    const float w[5] = float[](0.227027, 0.1945946, 0.1216216, 0.054054, 0.016216);
    vec3 sum = texture(u_source, v_uv).rgb * w[0];
    for (int i = 1; i < 5; i++) {
        sum += texture(u_source, v_uv + u_step * float(i) * 1.5).rgb * w[i];
        sum += texture(u_source, v_uv - u_step * float(i) * 1.5).rgb * w[i];
    }
    f_color = vec4(sum, 1.0);
}
