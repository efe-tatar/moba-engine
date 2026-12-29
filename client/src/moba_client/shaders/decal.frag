#version 330
// A soft ring on the ground: selection circles, click markers.
uniform vec3 u_color;
uniform float u_alpha;
uniform float u_thickness;
in vec2 v_quad;
out vec4 f_color;

void main() {
    float d = length(v_quad);
    float edge = fwidth(d) * 1.5;
    float ring = smoothstep(1.0 - u_thickness - edge, 1.0 - u_thickness, d)
               * (1.0 - smoothstep(1.0 - edge, 1.0, d));
    if (ring <= 0.0) discard;
    f_color = vec4(u_color, ring * u_alpha);
}
