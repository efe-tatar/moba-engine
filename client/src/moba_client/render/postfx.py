"""HDR render target and the post-processing chain: bloom, tone mapping, grading."""

import struct
from collections.abc import Callable

import moderngl

BLOOM_THRESHOLD = 1.0
"""Linear brightness above which pixels start to glow."""
BLOOM_STRENGTH = 0.9
BLOOM_PASSES = 2
EXPOSURE = 1.0
MSAA_SAMPLES = 4


class PostFX:
    def __init__(self, ctx: moderngl.Context, load: Callable[[str], str]) -> None:
        self.ctx = ctx
        vert = load("post.vert")
        self._bright = ctx.program(vertex_shader=vert, fragment_shader=load("bright.frag"))
        self._blur = ctx.program(vertex_shader=vert, fragment_shader=load("blur.frag"))
        self._composite = ctx.program(vertex_shader=vert, fragment_shader=load("composite.frag"))
        self._vaos = {
            p: ctx.vertex_array(p, [])  # pyright: ignore[reportUnknownMemberType]
            for p in (self._bright, self._blur, self._composite)
        }
        self.size = (0, 0)
        self.scene: moderngl.Framebuffer | None = None
        """Draw the 3D scene here (HDR, multisampled)."""
        self._resolved: moderngl.Framebuffer | None = None
        self._resolved_tex: moderngl.Texture | None = None
        self._bloom: list[tuple[moderngl.Texture, moderngl.Framebuffer]] = []

    def resize(self, width: int, height: int) -> None:
        if (width, height) == self.size or width <= 0 or height <= 0:
            return
        self.release()
        self.size = (width, height)
        ctx = self.ctx
        try:
            color = ctx.renderbuffer((width, height), 4, samples=MSAA_SAMPLES, dtype="f2")
            depth = ctx.depth_renderbuffer((width, height), samples=MSAA_SAMPLES)
        except moderngl.Error:  # no multisampled float targets: go without anti-aliasing
            color = ctx.renderbuffer((width, height), 4, dtype="f2")
            depth = ctx.depth_renderbuffer((width, height))
        self.scene = ctx.framebuffer(color_attachments=[color], depth_attachment=depth)
        self._resolved_tex = self._texture(width, height)
        self._resolved = ctx.framebuffer(color_attachments=[self._resolved_tex])
        half = (max(1, width // 2), max(1, height // 2))
        for _ in range(2):
            tex = self._texture(*half)
            self._bloom.append((tex, ctx.framebuffer(color_attachments=[tex])))

    def finish(self, target: moderngl.Framebuffer) -> None:
        """Turn the HDR scene into the final picture on `target`."""
        assert self.scene and self._resolved and self._resolved_tex and self._bloom
        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE | moderngl.BLEND)
        ctx.copy_framebuffer(self._resolved, self.scene)  # resolves the anti-aliasing

        (a_tex, a_fbo), (b_tex, b_fbo) = self._bloom
        a_fbo.use()
        self._resolved_tex.use(0)
        _set(self._bright, "u_scene", struct.pack("i", 0))
        _set(self._bright, "u_threshold", struct.pack("f", BLOOM_THRESHOLD))
        self._vaos[self._bright].render(vertices=3)
        w, h = max(1, self.size[0] // 2), max(1, self.size[1] // 2)
        for _ in range(BLOOM_PASSES):
            for src, dst, step in ((a_tex, b_fbo, (1 / w, 0.0)), (b_tex, a_fbo, (0.0, 1 / h))):
                dst.use()
                src.use(0)
                _set(self._blur, "u_source", struct.pack("i", 0))
                _set(self._blur, "u_step", struct.pack("2f", *step))
                self._vaos[self._blur].render(vertices=3)

        target.use()
        self._resolved_tex.use(0)
        a_tex.use(1)
        _set(self._composite, "u_scene", struct.pack("i", 0))
        _set(self._composite, "u_bloom", struct.pack("i", 1))
        _set(self._composite, "u_bloom_strength", struct.pack("f", BLOOM_STRENGTH))
        _set(self._composite, "u_exposure", struct.pack("f", EXPOSURE))
        self._vaos[self._composite].render(vertices=3)

    def release(self) -> None:
        for obj in (self.scene, self._resolved, self._resolved_tex):
            if obj is not None:
                obj.release()
        for tex, fbo in self._bloom:
            tex.release()
            fbo.release()
        self.scene = self._resolved = self._resolved_tex = None
        self._bloom = []
        self.size = (0, 0)

    def _texture(self, width: int, height: int) -> moderngl.Texture:
        tex = self.ctx.texture((width, height), 4, dtype="f2")
        tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        tex.repeat_x = tex.repeat_y = False
        return tex


def _set(prog: moderngl.Program, name: str, data: bytes) -> None:
    try:
        uniform = prog[name]
    except KeyError:
        return
    if isinstance(uniform, moderngl.Uniform):
        uniform.write(data)
