#version 330
// Outlines: each box drawn again, a little bigger, showing only its back faces.
// Where the real box is in front, it hides the copy; around the edges a rim shows.
uniform mat4 u_view_proj;
in vec3 in_pos;
in mat4 i_model;
in vec4 i_color;  // rgb (linear, may be above 1 to glow), a = rim width in world units
out vec3 v_color;

void main() {
    vec3 size = vec3(length(i_model[0].xyz), length(i_model[1].xyz), length(i_model[2].xyz));
    vec3 grow = 1.0 + 2.0 * i_color.a / max(size, vec3(1e-3));
    gl_Position = u_view_proj * (i_model * vec4(in_pos * grow, 1.0));
    v_color = i_color.rgb;
}
