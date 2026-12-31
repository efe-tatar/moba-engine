"""Animations for the box models: each clip turns a time into a Frame.

Clips work on any model without naming its parts. A part that swings when walking is a leg,
or an arm when its joint is high (at least ARM_JOINT); its side comes from where it sits
(+z is the right). Models without arms (Yusuf) use their whole body instead: a lunge to
attack, rearing up to cast.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

from moba_client.render.hero_model import MAX_SWING, Frame, Part, walk_frame
from moba_shared.protocol import unpack_action
from moba_shared.units import Action

ARM_JOINT = 0.6
"""Swinging parts with a joint at least this high are arms; lower ones are legs."""
WALK_CYCLES = 3.4
"""Walk cycles per second (a hero at normal speed)."""


@dataclass(frozen=True, slots=True)
class Clip:
    name: str
    duration: float
    """Seconds; a clip that loops repeats after this long."""
    loop: bool
    play: Callable[[tuple[Part, ...], float], Frame]
    """(parts, seconds since the clip started) -> frame."""


def is_arm(part: Part) -> bool:
    return part.swing != 0 and part.pivot_y >= ARM_JOINT


def is_leg(part: Part) -> bool:
    return part.swing != 0 and part.pivot_y < ARM_JOINT


def _right(part: Part) -> bool:
    return part.center[2] > 0


def _has_arms(parts: tuple[Part, ...]) -> bool:
    return any(is_arm(p) for p in parts)


def _ease(u: float) -> float:
    """0 -> 1, smooth at both ends."""
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


def _envelope(u: float, attack: float, hold: float, release: float) -> float:
    """Rises over [0, attack], stays up until hold, falls back to 0 by release."""
    if u < attack:
        return _ease(u / attack)
    if u < hold:
        return 1.0
    return 1.0 - _ease((u - hold) / (release - hold))


def idle(parts: tuple[Part, ...], t: float) -> Frame:
    """Breathing, and the arms hanging loose."""
    breathe = math.sin(t * 2.1)
    limbs = tuple(
        (0.06 * math.sin(t * 1.4) * (1 if _right(p) else -1) if is_arm(p) else 0.0) for p in parts
    )
    return Frame(limbs, lift=0.012 * breathe)


def walk(parts: tuple[Part, ...], t: float) -> Frame:
    """Walking on the spot: the same swing as in the game, with a little bounce."""
    phase = t * WALK_CYCLES * math.tau
    swing = math.sin(phase)
    return Frame(
        tuple(swing * p.swing * MAX_SWING for p in parts),
        lift=0.025 * abs(math.cos(phase)),
    )


ATTACK_TIME = 0.5


def attack(parts: tuple[Part, ...], t: float) -> Frame:
    """The right arm draws back and strikes; without arms, the whole body lunges."""
    u = t / ATTACK_TIME
    wind = _envelope(u, 0.4, 0.45, 0.55)  # arm back
    strike = _envelope(u - 0.4, 0.12, 0.25, 0.6)  # then forward, and back to rest
    lean = -0.14 * strike + 0.06 * wind
    if not _has_arms(parts):
        return Frame(forward=0.22 * strike - 0.06 * wind, pitch=lean * 1.4)
    limbs = tuple((-0.9 * wind + 1.7 * strike if is_arm(p) and _right(p) else 0.0) for p in parts)
    return Frame(limbs, forward=0.06 * strike, pitch=lean)


CAST_TIME = 0.75


def cast(parts: tuple[Part, ...], t: float) -> Frame:
    """Both arms rise forward and up, hold, and come down; without arms, a rear up."""
    up = _envelope(t / CAST_TIME, 0.35, 0.7, 1.0)
    if not _has_arms(parts):
        return Frame(pitch=0.4 * up, lift=0.08 * up)
    limbs = tuple((2.4 * up if is_arm(p) else 0.0) for p in parts)
    return Frame(limbs, lift=0.05 * up, pitch=0.05 * up)


def stunned(parts: tuple[Part, ...], t: float) -> Frame:
    """Dazed: swaying on the spot, arms limp."""
    limbs = tuple(
        (0.25 * math.sin(t * 5.0 + (0 if _right(p) else 1.5)) if is_arm(p) else 0.0) for p in parts
    )
    return Frame(limbs, roll=0.12 * math.sin(t * 4.0), pitch=0.06 * math.sin(t * 2.7))


DEATH_TIME = 0.9
DEATH_REST = 1.2
"""Seconds the model lies still before the clip starts over."""


def death(parts: tuple[Part, ...], t: float) -> Frame:
    """Tips over onto its side and stays down."""
    fall = _ease(t / DEATH_TIME) ** 1.6  # starts slowly, then drops
    width = max((abs(p.center[2]) + p.size[2] / 2 for p in parts), default=0.2)
    limbs = tuple((0.5 * fall if is_arm(p) else -0.2 * fall if is_leg(p) else 0.0) for p in parts)
    return Frame(limbs, roll=fall * math.pi / 2, lift=width * fall * 0.5)


CLIPS: tuple[Clip, ...] = (
    Clip("idle", math.tau / 0.7, True, idle),
    Clip("walk", 1 / WALK_CYCLES, True, walk),
    Clip("attack", ATTACK_TIME, False, attack),
    Clip("cast", CAST_TIME, False, cast),
    Clip("stunned", math.tau, True, stunned),
    Clip("death", DEATH_TIME + DEATH_REST, False, death),
)
"""Every animation, in the order the inspector lists them."""


def clip(name: str) -> Clip:
    return next(c for c in CLIPS if c.name == name)


def frame_at(c: Clip, parts: tuple[Part, ...], t: float, pause: float = 0.6) -> Frame:
    """A frame of a clip played over and over; one-shot clips wait `pause` seconds at rest
    between plays."""
    period = c.duration if c.loop else c.duration + pause
    return c.play(parts, t % period)


DEATH_SHOWN = 2.8
"""Seconds a fallen hero stays on screen: it falls, lies still, then sinks out of sight."""
SINK_TIME = 0.7
SINK_DEPTH = 0.9


@dataclass(slots=True)
class _Playing:
    clip: Clip
    start: float


class UnitAnimator:
    """Picks what each unit plays in the game, from what its snapshots say.

    Dying beats being stunned, which beats an attack or a cast; those move the arms and the
    body, while the legs keep walking underneath. Otherwise a unit walks or stands, breathing.
    """

    def __init__(self) -> None:
        self._actions: dict[int, int] = {}
        self._playing: dict[int, _Playing] = {}
        self._died: dict[int, float] = {}
        self._stunned: dict[int, float] = {}

    def frame(
        self, unit_id: int, parts: tuple[Part, ...], state: "AnimState", swing: float, now: float
    ) -> Frame | None:
        """This unit's pose now; None once a dead unit should no longer be drawn."""
        if state.dead:
            self._playing.pop(unit_id, None)
            died = self._died.setdefault(unit_id, now)
            return _fallen(parts, now - died)
        self._died.pop(unit_id, None)
        self._note_action(unit_id, state.action, now)
        if state.stunned:
            since = self._stunned.setdefault(unit_id, now)
            return stunned(parts, now - since)
        self._stunned.pop(unit_id, None)
        base = _blend_idle(walk_frame(parts, swing), idle(parts, now))
        playing = self._playing.get(unit_id)
        if playing is None:
            return base
        t = now - playing.start
        if t >= playing.clip.duration:
            del self._playing[unit_id]
            return base
        return _over_legs(playing.clip.play(parts, t), base, parts)

    def forget_except(self, alive: set[int]) -> None:
        for table in (self._actions, self._playing, self._died, self._stunned):
            for uid in [u for u in table if u not in alive]:
                del table[uid]

    def _note_action(self, unit_id: int, action: int, now: float) -> None:
        last = self._actions.get(unit_id)
        self._actions[unit_id] = action
        if last is None or last == action:
            return  # nothing new (or the first time we see this unit: it is old news)
        kind, _ = unpack_action(action)
        name = ACTION_CLIPS.get(kind)
        if name is not None:
            self._playing[unit_id] = _Playing(clip(name), now)


@dataclass(frozen=True, slots=True)
class AnimState:
    """What the animator needs to know about a unit (from its snapshot)."""

    dead: bool
    stunned: bool
    action: int


ACTION_CLIPS: dict[int, str] = {Action.ATTACK: "attack", Action.CAST: "cast"}


def _blend_idle(walking: Frame, breathing: Frame) -> Frame:
    limbs = tuple(a + b for a, b in zip(walking.limbs, breathing.limbs, strict=True))
    return Frame(limbs, lift=walking.lift + breathing.lift)


def _over_legs(action: Frame, base: Frame, parts: tuple[Part, ...]) -> Frame:
    """An action on top of the walk: its arms and body, the walk's legs (and the walk's arm
    swing wherever the action leaves an arm alone)."""
    moved = (*action.limbs, *(0.0,) * (len(parts) - len(action.limbs)))
    limbs = tuple(
        b if is_leg(p) or not a else a for p, b, a in zip(parts, base.limbs, moved, strict=True)
    )
    return Frame(limbs, base.lift + action.lift, action.forward, action.pitch, action.roll)


def _fallen(parts: tuple[Part, ...], t: float) -> Frame | None:
    if t >= DEATH_SHOWN:
        return None
    f = death(parts, min(t, DEATH_TIME))
    sinking = max(0.0, (t - (DEATH_SHOWN - SINK_TIME)) / SINK_TIME)
    return Frame(f.limbs, f.lift - SINK_DEPTH * _ease(sinking), f.forward, f.pitch, f.roll)
