"""High-angle 3/4 camera looking at a point on the ground."""

import math
from collections.abc import Callable

from pyglm import glm

from moba_shared.geometry import Vec2

PITCH = math.radians(56)
"""Angle above the horizon."""
FOV = math.radians(30)
"""Narrow field of view: less perspective distortion, a diorama look."""
MIN_DISTANCE = 10.0
MAX_DISTANCE = 34.0
PICK_STEP = 0.05
"""Ray-march step (world units) when looking for the ground under the cursor."""
MAX_GROUND = 10.0
"""No ground is higher than this."""


class Camera:
    def __init__(self) -> None:
        self.target = Vec2(0.0, 0.0)
        """Ground point at the centre of the screen (grid coordinates)."""
        self.distance = 22.0
        self.aspect = 16 / 9

    def eye(self) -> glm.vec3:
        return glm.vec3(
            self.target.x,
            math.sin(PITCH) * self.distance,
            self.target.y + math.cos(PITCH) * self.distance,
        )

    def view_proj(self) -> glm.mat4:
        center = glm.vec3(self.target.x, 0.0, self.target.y)
        view = glm.lookAt(self.eye(), center, glm.vec3(0.0, 1.0, 0.0))
        proj = glm.perspective(FOV, self.aspect, 0.5, 200.0)
        return proj * view

    def zoom(self, steps: float) -> None:
        self.distance = min(MAX_DISTANCE, max(MIN_DISTANCE, self.distance * 0.9**steps))

    def pan(self, dx: float, dy: float, bounds: tuple[float, float] | None = None) -> None:
        x, y = self.target.x + dx, self.target.y + dy
        if bounds is not None:
            x = min(max(x, 0.0), bounds[0])
            y = min(max(y, 0.0), bounds[1])
        self.target = Vec2(x, y)

    def ground_point(
        self,
        ndc_x: float,
        ndc_y: float,
        height_at: Callable[[float, float], float] | None = None,
    ) -> Vec2 | None:
        """Where the ray through this screen point (-1..1 each) hits the ground.

        Without `height_at` the ground is the plane y = 0; with it, the ray is marched down
        until it meets the ground height that function gives (raised floors, steps).
        """
        inverse = glm.inverse(self.view_proj())
        near = inverse * glm.vec4(ndc_x, ndc_y, -1.0, 1.0)
        far = inverse * glm.vec4(ndc_x, ndc_y, 1.0, 1.0)
        a = glm.vec3(near) / near.w
        b = glm.vec3(far) / far.w
        direction = glm.normalize(b - a)
        if direction.y >= 0:
            return None
        if height_at is not None:
            p = a + direction * max(0.0, (a.y - MAX_GROUND) / -direction.y)
            while p.y > 0.0:
                if p.y <= height_at(p.x, p.z):
                    return Vec2(p.x, p.z)
                p += direction * PICK_STEP
        hit = a + direction * (-a.y / direction.y)
        return Vec2(hit.x, hit.z)

    def to_screen(
        self, ground: Vec2, height: float, width_px: int, height_px: int
    ) -> tuple[float, float] | None:
        """Window pixel position (origin top-left) of a point above the ground."""
        clip = self.view_proj() * glm.vec4(ground.x, height, ground.y, 1.0)
        if clip.w <= 0:
            return None
        x, y = clip.x / clip.w, clip.y / clip.w
        return (x + 1) / 2 * width_px, (1 - y) / 2 * height_px
