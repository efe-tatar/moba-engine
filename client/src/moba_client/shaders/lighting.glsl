// Shared lighting: warm sun, cool ambient, mist that thickens below the floor.
uniform vec3 u_sun_dir;
uniform vec3 u_sun_color;
uniform vec3 u_ambient;
uniform vec3 u_fog_color;
uniform vec3 u_eye;

vec3 light(vec3 albedo, vec3 normal, float ao) {
    float sun = max(dot(normalize(normal), u_sun_dir), 0.0);
    return albedo * (u_ambient * ao + u_sun_color * sun * mix(0.6, 1.0, ao));
}

vec3 fog(vec3 color, vec3 world) {
    float below = clamp(-world.y / 3.2, 0.0, 1.0);
    float far = clamp((distance(world, u_eye) - 30.0) / 50.0, 0.0, 1.0);
    return mix(color, u_fog_color, max(below * below * (3.0 - 2.0 * below), far * 0.6));
}
