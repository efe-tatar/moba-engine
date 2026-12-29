#version 330
// Shapes painted on the ground: rings, discs and cones (selection, click markers, areas).
uniform vec3 u_color;
uniform float u_alpha;
uniform float u_intensity;  // above 1: glows
uniform float u_thickness;  // ring width, as a fraction of the radius
uniform float u_fill;       // 0 = ring only, 1 = filled disc
uniform float u_direction;  // cone direction (radians, ground plane)
uniform float u_half_angle; // >= pi: full circle
in vec2 v_quad;
out vec4 f_color;

void main() {
    float d = length(v_quad);
    float edge = fwidth(d) * 1.5;
    float outer = 1.0 - smoothstep(1.0 - edge, 1.0, d);
    float ring = smoothstep(1.0 - u_thickness - edge, 1.0 - u_thickness, d) * outer;
    float shape = max(ring, outer * u_fill);
    if (u_half_angle < 3.14159) {
        float a = atan(v_quad.y, v_quad.x) - u_direction;
        a = abs(mod(a + 3.14159265, 6.2831853) - 3.14159265);
        float side = 1.0 - smoothstep(u_half_angle - 0.03, u_half_angle, a);
        float side_line = smoothstep(u_half_angle - 0.08, u_half_angle - 0.03, a) * side;
        shape = max(shape * side, side_line * outer);
    }
    if (shape <= 0.0) discard;
    f_color = vec4(pow(u_color, vec3(2.2)) * u_intensity, shape * u_alpha);
}
