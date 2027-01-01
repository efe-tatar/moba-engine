"""Animations for the jointed rigs (render/rig.py), and the animator that plays them in game.

Clips are functions of time that return a RigPose. Most are made of keyframes: poses at set
times, eased from one to the next. Actions (attack, cast) are added on top of the idle or
walk underneath, so legs keep walking while the head and wings act; being stunned and dying
replace everything.

Telegraphs come from the wind-up: every attack and cast first draws back or rears up, so it
can be seen coming, then snaps forward at the moment the server releases it.
"""

import itertools
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from moba_client.render.animation import DEATH_SHOWN, SINK_DEPTH, SINK_TIME, AnimState
from moba_client.render.rig import NO_TURN, Angles, Rig, RigPose
from moba_shared.protocol import unpack_action
from moba_shared.units import Action

GAIT = 1.6
"""Full strides (both legs) per second, when a clip plays on the spot."""
STRIDE = 1.9
"""Cells walked per full stride in the game."""
ATTACK_RELEASE = 0.25
"""When the attack clip snaps forward: Yusuf's attack wind-up (data/heroes/yusuf.toml)."""
ATTACK_TIME = 0.55
CAST_RELEASE = 0.3
CAST_TIME = 0.75
DEATH_TIME = 0.9
STUN_EASE = 0.15
"""Seconds a stun takes to sink in, so the pose does not jump."""


def _ease(u: float) -> float:
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


def _pitch(a: float) -> Angles:
    return (a, 0.0, 0.0)


def _yaw(a: float) -> Angles:
    return (0.0, 0.0, a)


def _is_dragon(rig: Rig) -> bool:
    return any(b.name == "tail_1" for b in rig.bones)


# --- Combining poses ------------------------------------------------------------------------


def _mix(a: Angles, b: Angles, w: float) -> Angles:
    return (a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w, a[2] + (b[2] - a[2]) * w)


def blend(a: RigPose, b: RigPose, w: float) -> RigPose:
    """From a (w = 0) to b (w = 1)."""
    names = set(a.turns) | set(b.turns)
    turns = {n: _mix(a.turns.get(n, NO_TURN), b.turns.get(n, NO_TURN), w) for n in names}
    return RigPose(
        turns,
        a.lift + (b.lift - a.lift) * w,
        a.forward + (b.forward - a.forward) * w,
        a.pitch + (b.pitch - a.pitch) * w,
        a.roll + (b.roll - a.roll) * w,
    )


def add(a: RigPose, b: RigPose) -> RigPose:
    """b on top of a."""
    turns = dict(a.turns)
    for name, t in b.turns.items():
        base = turns.get(name, NO_TURN)
        turns[name] = (base[0] + t[0], base[1] + t[1], base[2] + t[2])
    return RigPose(
        turns, a.lift + b.lift, a.forward + b.forward, a.pitch + b.pitch, a.roll + b.roll
    )


@dataclass(frozen=True, slots=True)
class Key:
    """A pose at a moment of a keyframed clip."""

    at: float
    turns: Mapping[str, Angles] = field(default_factory=dict[str, Angles])
    lift: float = 0.0
    forward: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0

    def pose(self) -> RigPose:
        return RigPose(self.turns, self.lift, self.forward, self.pitch, self.roll)


def keyed(keys: tuple[Key, ...], t: float) -> RigPose:
    """The pose at time t, eased between the keys either side (held after the last)."""
    if t <= keys[0].at:
        return keys[0].pose()
    for a, b in itertools.pairwise(keys):
        if t < b.at:
            return blend(a.pose(), b.pose(), _ease((t - a.at) / (b.at - a.at)))
    return keys[-1].pose()


def _sides(make: Callable[[int, str], dict[str, Angles]]) -> dict[str, Angles]:
    """The same turns on both sides, mirrored: make(s, side) with s -1 = left, 1 = right."""
    out: dict[str, Angles] = {}
    for s, side in ((-1, "l"), (1, "r")):
        out |= make(s, side)
    return out


# --- Idle and walking -------------------------------------------------------------------------


def rest(_rig: Rig, _t: float) -> RigPose:
    return RigPose()


def idle(rig: Rig, t: float) -> RigPose:
    """Breathing and looking around; a dragon's tail sways and its jaw works a little."""
    breathe = math.sin(t * 2.0)
    look = 0.35 * math.sin(t * 0.55)
    if _is_dragon(rig):
        return RigPose(
            {
                "chest": _pitch(0.02 * breathe),
                "neck_1": (0.04 * breathe, 0.0, look * 0.5),
                "head": (-0.04 * breathe, 0.0, look * 0.5),
                "jaw": _pitch(-0.08 * max(0.0, math.sin(t * 0.9)) ** 4),
                "tail_1": _yaw(0.25 * math.sin(t * 1.1)),
                "tail_2": _yaw(0.3 * math.sin(t * 1.1 - 0.7)),
                "tail_3": _yaw(0.35 * math.sin(t * 1.1 - 1.4)),
                "wing_arm_l": (0.0, 0.05 * breathe, 0.0),
                "wing_arm_r": (0.0, -0.05 * breathe, 0.0),
            },
            lift=0.006 * breathe,
        )
    arms = 0.04 * math.sin(t * 1.3)
    return RigPose(
        {
            "chest": _pitch(0.025 * breathe),
            "neck": _yaw(look * 0.4),
            "head": _yaw(look * 0.6),
            "upper_arm_l": _pitch(arms),
            "upper_arm_r": _pitch(-arms),
            "forearm_l": _pitch(0.1),
            "forearm_r": _pitch(0.1),
            "thigh_l": _pitch(0.06),
            "thigh_r": _pitch(0.06),
            "shin_l": _pitch(-0.1),
            "shin_r": _pitch(-0.1),
        },
        lift=-0.004 + 0.004 * breathe,
    )


def _step(phase: float, stride: float, knee: float) -> tuple[float, float]:
    """(upper bone, lower bone) of a leg at this point of its stride: the upper bone swings,
    the lower one folds back while the foot comes forward, and stays near straight on the
    ground."""
    swing = stride * math.sin(phase)
    fold = -knee * max(0.0, math.cos(phase)) ** 1.5
    return swing, fold


def walk_at(rig: Rig, p: float) -> RigPose:
    """The walk cycle at a phase (radians; one turn is a full stride)."""
    bob = math.cos(2 * p)
    turns: dict[str, Angles] = {}
    if _is_dragon(rig):
        # A trot: each front leg moves with the back leg on the other side.
        for side, offset in (("l", 0.0), ("r", math.pi)):
            upper, lower = _step(p + offset, 0.45, 0.9)
            turns[f"upper_leg_{side}"] = _pitch(upper)
            turns[f"foreleg_{side}"] = _pitch(lower)
            thigh, shin = _step(p + offset + math.pi, 0.4, 0.6)
            turns[f"thigh_{side}"] = _pitch(thigh)
            turns[f"shin_{side}"] = _pitch(shin)
        turns |= {
            "hips": _yaw(0.08 * math.sin(p)),
            "chest": _yaw(-0.1 * math.sin(p)),
            "neck_1": (0.06 * bob, 0.0, 0.08 * math.sin(p)),
            "head": _pitch(-0.07 * bob),
            "tail_1": _yaw(0.2 * math.sin(p - 0.6)),
            "tail_2": _yaw(0.25 * math.sin(p - 1.2)),
            "tail_3": _yaw(0.3 * math.sin(p - 1.8)),
            "wing_arm_l": (0.0, 0.08 * bob, 0.0),
            "wing_arm_r": (0.0, -0.08 * bob, 0.0),
        }
        return RigPose(turns, lift=0.015 * bob)
    for side, offset in (("l", 0.0), ("r", math.pi)):
        thigh, shin = _step(p + offset, 0.5, 0.95)
        turns[f"thigh_{side}"] = _pitch(thigh)
        turns[f"shin_{side}"] = _pitch(shin - 0.05)
        arm = -0.45 * math.sin(p + offset)  # each arm swings with the opposite leg
        turns[f"upper_arm_{side}"] = _pitch(arm)
        turns[f"forearm_{side}"] = _pitch(0.25 + 0.3 * max(0.0, arm))
    turns |= {
        "pelvis": _yaw(0.12 * math.sin(p)),
        "spine": _pitch(-0.04),
        "chest": _yaw(-0.2 * math.sin(p)),
        "neck": _yaw(0.08 * math.sin(p)),
        "head": _pitch(0.03 * bob),
    }
    return RigPose(turns, lift=0.02 * bob - 0.015)


def walk(rig: Rig, t: float) -> RigPose:
    return walk_at(rig, t * GAIT * math.tau)


# --- Attack and cast ----------------------------------------------------------------------------


def _dragon_spread(amount: float) -> dict[str, Angles]:
    """Wings opened out wide (amount 1) from their folded rest."""
    return _sides(
        lambda s, side: {
            f"wing_arm_{side}": (0.0, 0.35 * s * amount, 0.55 * s * amount),
            f"wing_hand_{side}": (0.0, 0.0, 0.75 * s * amount),
        }
    )


_DRAGON_ATTACK = (
    Key(0.0),
    # Wind-up: the head rears back and up, the jaw parts, the body leans back.
    Key(
        ATTACK_RELEASE - 0.03,
        {
            "neck_1": _pitch(0.4),
            "neck_2": _pitch(0.15),
            "head": _pitch(0.25),
            "jaw": _pitch(-0.2),
            "chest": _pitch(0.06),
            "tail_1": _pitch(-0.15),
        },
        forward=-0.03,
        pitch=0.04,
    ),
    # Release: the head snaps forward, jaw wide, as the bolt leaves.
    Key(
        ATTACK_RELEASE + 0.05,
        {
            "neck_1": _pitch(-0.3),
            "neck_2": _pitch(0.0),
            "head": _pitch(0.15),
            "jaw": _pitch(-0.65),
            "chest": _pitch(-0.04),
            "tail_1": _pitch(0.1),
        },
        forward=0.05,
        pitch=-0.05,
    ),
    Key(ATTACK_TIME),
)

_DRAGON_CAST = (
    Key(0.0),
    # Rear up on the hind legs, wings flung open, head high, drawing a breath.
    Key(
        CAST_RELEASE,
        {
            **_sides(
                lambda _s, side: {
                    f"upper_leg_{side}": _pitch(0.75),
                    f"foreleg_{side}": _pitch(-1.1),
                    f"thigh_{side}": _pitch(-0.4),
                }
            ),
            **_dragon_spread(1.0),
            "neck_1": _pitch(0.2),
            "head": _pitch(-0.25),
            "jaw": _pitch(-0.35),
            "tail_1": _pitch(0.3),
        },
        lift=0.08,
        pitch=0.4,
    ),
    # Slam down and forward, the jaw thrown wide.
    Key(
        CAST_RELEASE + 0.15,
        {
            **_sides(
                lambda _s, side: {
                    f"upper_leg_{side}": _pitch(0.15),
                    f"foreleg_{side}": _pitch(-0.1),
                    f"thigh_{side}": _pitch(0.1),
                }
            ),
            **_dragon_spread(0.8),
            "neck_1": _pitch(-0.2),
            "neck_2": _pitch(0.0),
            "head": _pitch(0.2),
            "jaw": _pitch(-0.8),
            "tail_1": _pitch(-0.2),
        },
        forward=0.1,
        pitch=-0.1,
    ),
    Key(CAST_TIME),
)

_HUMAN_ATTACK = (
    Key(0.0),
    Key(
        ATTACK_RELEASE - 0.03,
        {"upper_arm_r": _pitch(-0.9), "forearm_r": _pitch(1.3), "chest": _yaw(0.35)},
        forward=-0.02,
    ),
    Key(
        ATTACK_RELEASE + 0.05,
        {
            "upper_arm_r": _pitch(1.5),
            "forearm_r": _pitch(0.15),
            "chest": _yaw(-0.35),
            "spine": _pitch(-0.15),
        },
        forward=0.06,
    ),
    Key(ATTACK_TIME),
)

_HUMAN_CAST = (
    Key(0.0),
    Key(
        CAST_RELEASE,
        {
            **_sides(
                lambda _s, side: {
                    f"upper_arm_{side}": _pitch(2.6),
                    f"forearm_{side}": _pitch(0.3),
                }
            ),
            "chest": _pitch(0.12),
            "head": _pitch(0.25),
        },
        lift=0.02,
    ),
    Key(
        CAST_RELEASE + 0.15,
        {
            **_sides(
                lambda _s, side: {
                    f"upper_arm_{side}": _pitch(1.5),
                    f"forearm_{side}": _pitch(0.05),
                }
            ),
            "spine": _pitch(-0.15),
        },
        forward=0.05,
    ),
    Key(CAST_TIME),
)


def attack(rig: Rig, t: float) -> RigPose:
    return keyed(_DRAGON_ATTACK if _is_dragon(rig) else _HUMAN_ATTACK, t)


def cast(rig: Rig, t: float) -> RigPose:
    return keyed(_DRAGON_CAST if _is_dragon(rig) else _HUMAN_CAST, t)


# --- Stunned and dying -------------------------------------------------------------------------


def stunned(rig: Rig, t: float) -> RigPose:
    """Dazed: head hanging and lolling, wings drooping, tail limp, swaying on bent legs."""
    w = _ease(t / STUN_EASE)
    loll = math.sin(t * 2.6)
    if _is_dragon(rig):
        pose = RigPose(
            {
                **_sides(
                    lambda s, side: {
                        f"upper_leg_{side}": _pitch(0.15),
                        f"foreleg_{side}": _pitch(-0.3),
                        f"thigh_{side}": _pitch(0.15),
                        f"shin_{side}": _pitch(-0.25),
                        f"wing_arm_{side}": (0.0, 0.5 * s, 0.0),
                    }
                ),
                "neck_1": (-0.35, 0.0, 0.15 * loll),
                "neck_2": _pitch(-0.1),
                "head": (-0.1 + 0.08 * math.sin(t * 3.1), 0.0, 0.25 * loll),
                "jaw": _pitch(-0.15),
                "tail_1": _pitch(0.25),
                "tail_2": _pitch(0.15),
                "tail_3": _pitch(0.3),
            },
            lift=-0.04,
            pitch=-0.04,
            roll=0.1 * math.sin(t * 3.0),
        )
    else:
        pose = RigPose(
            {
                **_sides(
                    lambda s, side: {
                        f"upper_arm_{side}": (0.1 * math.sin(t * 4 + s), 0.0, 0.0),
                        f"forearm_{side}": _pitch(0.05),
                        f"thigh_{side}": _pitch(0.2),
                        f"shin_{side}": _pitch(-0.35),
                    }
                ),
                "spine": _pitch(-0.1),
                "neck": _pitch(-0.3),
                "head": (-0.2, 0.0, 0.3 * loll),
            },
            lift=-0.04,
            roll=0.1 * math.sin(t * 3.0),
        )
    return blend(RigPose(), pose, w)


_DRAGON_DEATH = (
    Key(0.0),
    # A jolt: the head thrown up, the jaw open.
    Key(0.25, {"neck_1": _pitch(0.35), "jaw": _pitch(-0.5), "head": _pitch(0.15)}, 0.03, pitch=0.1),
    # Over onto its side, legs stiff, wings and tail limp.
    Key(
        DEATH_TIME,
        {
            **_sides(
                lambda s, side: {
                    f"upper_leg_{side}": _pitch(0.5),
                    f"foreleg_{side}": _pitch(0.3),
                    f"thigh_{side}": _pitch(0.35),
                    f"shin_{side}": _pitch(0.6),
                    f"wing_arm_{side}": (0.0, 0.7 * s, 0.3 * s),
                }
            ),
            "neck_1": _pitch(-0.6),
            "head": _pitch(-0.3),
            "jaw": _pitch(-0.35),
            "tail_1": _pitch(0.3),
            "tail_2": _pitch(0.2),
        },
        lift=0.17,
        roll=math.pi / 2,
    ),
)

_HUMAN_DEATH = (
    Key(0.0),
    Key(0.25, {"head": _pitch(0.3), "spine": _pitch(0.15)}, pitch=0.05),
    Key(
        DEATH_TIME,
        {
            **_sides(
                lambda s, side: {
                    f"upper_arm_{side}": (0.4, -0.6 * s, 0.0),
                    f"thigh_{side}": _pitch(0.2),
                }
            ),
            "head": _pitch(0.2),
        },
        lift=0.16,
        roll=math.pi / 2,
    ),
)


def death(rig: Rig, t: float) -> RigPose:
    """Falls over onto its side, and stays down."""
    return keyed(_DRAGON_DEATH if _is_dragon(rig) else _HUMAN_DEATH, t)


def bend(rig: Rig, t: float) -> RigPose:
    """Each elbow and knee in turn folds all the way and back: what the joints can do."""
    u = (math.sin(t * 2.2) + 1) / 2
    if _is_dragon(rig):
        return RigPose(
            {
                "upper_leg_l": _pitch(0.6 * u),
                "foreleg_l": _pitch(-1.6 * u),
                "thigh_r": _pitch(0.5 * u),
                "shin_r": _pitch(-1.2 * u),
                "neck_1": _pitch(0.5 * u),
                "neck_2": _pitch(-0.4 * u),
                "head": _pitch(-0.3 * u),
                "jaw": _pitch(-0.6 * u),
                "tail_1": _pitch(-0.4 * u),
                "tail_2": _pitch(-0.5 * u),
                "tail_3": _pitch(-0.6 * u),
                "wing_arm_l": (0.0, 0.9 * u, 0.6 * u),
                "wing_hand_l": (0.0, 0.0, 0.9 * u),
                "wing_arm_r": (0.0, -0.9 * u, -0.6 * u),
                "wing_hand_r": (0.0, 0.0, -0.9 * u),
            }
        )
    return RigPose(
        {
            "upper_arm_r": _pitch(1.4 * u),
            "forearm_r": _pitch(1.9 * u),
            "upper_arm_l": (0.0, 1.2 * u, 0.0),
            "forearm_l": _pitch(1.6 * u),
            "thigh_l": _pitch(1.3 * u),
            "shin_l": _pitch(-1.9 * u),
            "spine": _pitch(-0.2 * u),
            "chest": _yaw(0.4 * u),
            "head": _yaw(-0.4 * u),
        }
    )


@dataclass(frozen=True, slots=True)
class RigClip:
    name: str
    duration: float
    loop: bool
    play: Callable[[Rig, float], RigPose]


DEATH_REST = 1.2
"""Seconds the inspector shows a fallen rig before the clip starts over."""

RIG_CLIPS: tuple[RigClip, ...] = (
    RigClip("rest", 1.0, True, rest),
    RigClip("idle", math.tau / 0.55, True, idle),
    RigClip("walk", 1 / GAIT, True, walk),
    RigClip("attack", ATTACK_TIME, False, attack),
    RigClip("cast", CAST_TIME, False, cast),
    RigClip("stunned", math.tau, True, stunned),
    RigClip("death", DEATH_TIME + DEATH_REST, False, death),
    RigClip("bend", math.tau / 2.2, True, bend),
)
"""Every rig animation, in the order the inspector lists them."""

ACTION_CLIPS: dict[int, Callable[[Rig, float], RigPose]] = {
    Action.ATTACK: attack,
    Action.CAST: cast,
}
ACTION_TIMES: dict[int, float] = {Action.ATTACK: ATTACK_TIME, Action.CAST: CAST_TIME}


# --- In the game ---------------------------------------------------------------------------------


@dataclass(slots=True)
class _Unit:
    pos: tuple[float, float]
    phase: float = 0.0
    walking: float = 0.0
    """0 standing .. 1 walking, eased."""
    action: int | None = None
    playing: int | None = None
    """The Action kind being played, and since when."""
    started: float = 0.0
    died: float | None = None
    stunned: float | None = None


class RigAnimator:
    """Picks each rig unit's pose from its snapshots: dying beats being stunned, which beats
    an attack or a cast; those play over the idle or walk underneath."""

    def __init__(self) -> None:
        self._units: dict[int, _Unit] = {}

    def pose(
        self,
        unit_id: int,
        rig: Rig,
        state: AnimState,
        pos: tuple[float, float],
        dt: float,
        now: float,
    ) -> RigPose | None:
        """This unit's pose now; None once a dead unit should no longer be drawn."""
        u = self._units.get(unit_id)
        if u is None:
            u = self._units[unit_id] = _Unit(pos, action=state.action)
        moved = math.hypot(pos[0] - u.pos[0], pos[1] - u.pos[1])
        u.pos = pos
        u.phase += moved / STRIDE * math.tau
        target = 1.0 if moved > 1e-4 else 0.0
        u.walking += (target - u.walking) * min(1.0, dt * 10.0)
        if state.dead:
            u.playing = None
            if u.died is None:
                u.died = now
            return _fallen(rig, now - u.died)
        u.died = None
        self._note_action(u, state.action, now)
        if state.stunned:
            if u.stunned is None:
                u.stunned = now
            return stunned(rig, now - u.stunned)
        u.stunned = None
        base = blend(idle(rig, now), walk_at(rig, u.phase), u.walking)
        if u.playing is None:
            return base
        t = now - u.started
        if t >= ACTION_TIMES[u.playing]:
            u.playing = None
            return base
        return add(base, ACTION_CLIPS[u.playing](rig, t))

    def forget_except(self, alive: set[int]) -> None:
        for uid in [u for u in self._units if u not in alive]:
            del self._units[uid]

    @staticmethod
    def _note_action(u: _Unit, action: int, now: float) -> None:
        last, u.action = u.action, action
        if last == action:
            return
        kind, _ = unpack_action(action)
        if kind in ACTION_CLIPS:
            u.playing, u.started = kind, now


def _fallen(rig: Rig, t: float) -> RigPose | None:
    if t >= DEATH_SHOWN:
        return None
    pose = death(rig, t)
    sinking = max(0.0, (t - (DEATH_SHOWN - SINK_TIME)) / SINK_TIME)
    return RigPose(
        pose.turns, pose.lift - SINK_DEPTH * _ease(sinking), pose.forward, pose.pitch, pose.roll
    )
