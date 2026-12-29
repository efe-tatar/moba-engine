// Shared lighting (linear colour space): warm sun with soft shadows, cool sky light,
// lantern-like point lights, and mist that thickens and darkens down into the void.
#define MAX_LIGHTS 32
uniform vec3 u_sun_dir;
uniform vec3 u_sun_color;
uniform vec3 u_ambient;
uniform vec3 u_fog_color;   // pale mist just under the floor
uniform vec3 u_void_color;  // the deep abyss far below
uniform int u_light_count;
uniform vec4 u_light_pos[MAX_LIGHTS];  // xyz + radius
uniform vec3 u_light_color[MAX_LIGHTS];
uniform vec3 u_eye;
uniform sampler2DShadow u_shadow_map;
uniform mat4 u_light_view_proj;
uniform float u_shadow_texel;

vec3 to_linear(vec3 c) {
    return pow(c, vec3(2.2));
}

float sun_visibility(vec3 world, vec3 normal) {
    vec4 l = u_light_view_proj * vec4(world + normal * 0.05, 1.0);
    vec3 s = l.xyz / l.w * 0.5 + 0.5;
    if (s.x < 0.0 || s.x > 1.0 || s.y < 0.0 || s.y > 1.0 || s.z > 1.0) {
        return 1.0;
    }
    float sum = 0.0;
    for (int x = -2; x <= 2; x++) {
        for (int y = -2; y <= 2; y++) {
            sum += texture(u_shadow_map, vec3(s.xy + vec2(x, y) * u_shadow_texel, s.z - 0.0008));
        }
    }
    return sum / 25.0;
}

vec3 light(vec3 albedo, vec3 normal, float ao, vec3 world) {
    vec3 n = normalize(normal);
    float sun = max(dot(n, u_sun_dir), 0.0);
    float visible = sun > 0.0 ? sun_visibility(world, n) : 0.0;
    float sky = mix(0.45, 1.0, n.y * 0.5 + 0.5);  // more sky light on upward faces
    vec3 ambient = u_ambient * sky * ao;
    vec3 lamps = vec3(0.0);
    for (int i = 0; i < u_light_count; i++) {
        vec3 to_light = u_light_pos[i].xyz - world;
        float d = length(to_light);
        float falloff = clamp(1.0 - d / u_light_pos[i].w, 0.0, 1.0);
        float facing = max(dot(n, to_light / max(d, 1e-4)), 0.0) * 0.75 + 0.25;
        lamps += u_light_color[i] * falloff * falloff * facing;
    }
    return albedo * (ambient + lamps * ao + u_sun_color * sun * visible * mix(0.55, 1.0, ao));
}

vec3 void_color(float y) {
    return mix(u_fog_color, u_void_color, smoothstep(0.0, 22.0, -y));
}

vec3 fog(vec3 color, vec3 world) {
    float below = 1.0 - exp(-max(-world.y - 0.5, 0.0) / 6.5);
    float far = clamp((distance(world, u_eye) - 45.0) / 60.0, 0.0, 1.0);
    return mix(color, void_color(world.y), max(below, far * 0.6));
}
