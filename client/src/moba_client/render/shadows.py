"""Sun shadow map: the scene's depth as seen from the sun."""

import math

import moderngl
from pyglm import glm

SHADOW_SIZE = 2048


class ShadowMap:
    def __init__(self, ctx: moderngl.Context) -> None:
        self.texture = ctx.depth_texture((SHADOW_SIZE, SHADOW_SIZE))
        self.texture.compare_func = "<="  # sample as sampler2DShadow (hardware comparison)
        self.texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.texture.repeat_x = self.texture.repeat_y = False
        self.fbo = ctx.framebuffer(depth_attachment=self.texture)
        self.view_proj = glm.mat4(1.0)

    @property
    def texel(self) -> float:
        return 1.0 / SHADOW_SIZE

    def fit(self, width: float, height: float, sun_dir: glm.vec3) -> None:
        """Cover a width x height map (plus margin) with the sun's view."""
        center = glm.vec3(width / 2, 0.0, height / 2)
        radius = math.hypot(width, height) / 2 + 2.0
        eye = center + sun_dir * (radius + 10.0)
        view = glm.lookAt(eye, center, glm.vec3(0.0, 1.0, 0.0))
        proj = glm.ortho(-radius, radius, -radius, radius, 0.1, 2 * radius + 20.0)
        self.view_proj = proj * view
