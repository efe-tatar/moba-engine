"""The sea on maps whose void is water: how far each spot is from a hull or rock, for foam."""

import numpy as np
from numpy.typing import NDArray

from moba_client.render.voxels import BlockWorld

SHORE_TEXELS = 4
"""Texels per cell in the shore distance texture."""
SHORE_FAR = 4.0
"""Distances (cells) are counted up to this; further is all open sea."""
SEA_MARGIN = 90.0
"""How far the sea plane reaches past the map, so the view never shows its edge."""


def shore_distances(world: BlockWorld) -> NDArray[np.float32]:
    """(height, width) * SHORE_TEXELS distances in cells from each texel to the nearest
    column standing in the water (0 inside one)."""
    grid = world.grid
    wet = np.array(
        [[world.in_water(x, z) for x in range(grid.width)] for z in range(grid.height)], bool
    )
    solid = np.kron(wet, np.ones((SHORE_TEXELS, SHORE_TEXELS), bool))
    far = SHORE_FAR * SHORE_TEXELS
    dist = np.where(solid, 0.0, far).astype(np.float32)
    steps = ((0, 1, 1.0), (1, 0, 1.0), (1, 1, 2**0.5), (1, -1, 2**0.5))
    for _ in range(int(far) + 1):  # chamfer distance: enough passes to reach `far`
        before = dist
        for dy, dx, cost in steps:
            for sign in (1, -1):
                dist = np.minimum(dist, _shifted(dist, dy * sign, dx * sign, far) + cost)
        if np.array_equal(before, dist):
            break
    # Texel centres inside a hull are 0; just outside they are one texel away: measure from
    # the hull's side instead.
    return np.clip((dist - 0.5) / SHORE_TEXELS, 0.0, SHORE_FAR).astype(np.float32)


def _shifted(a: NDArray[np.float32], dy: int, dx: int, fill: float) -> NDArray[np.float32]:
    """`a` moved by (dy, dx) texels, `fill` where nothing moved in."""
    out = np.full_like(a, fill)
    h, w = a.shape
    out[max(dy, 0) : h + min(dy, 0), max(dx, 0) : w + min(dx, 0)] = a[
        max(-dy, 0) : h + min(-dy, 0), max(-dx, 0) : w + min(-dx, 0)
    ]
    return out
