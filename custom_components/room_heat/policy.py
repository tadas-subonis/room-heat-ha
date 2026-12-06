"""Read-only boost-and-hold policy. Evaluating it never calls Home Assistant."""

from dataclasses import dataclass
from math import isfinite


@dataclass
class Controller:
    opening: int = 0
    phase: str = "idle"
    target: float | None = None
    begin: float = 0
    hold_at: float = 0
    last_move: float = -1e12
    corrected: bool = False
    closed_since: float | None = None
    hold_percent: int = 16
    probe_gap: float = 12
    minimum_boost_minutes: int = 15

    def decide(self, t, air, top, target, door, heat, fresh, outside):
        if door != "off":
            self.closed_since = None
        elif self.closed_since is None:
            self.closed_since = t
        previous_target = self.target
        self.target = target
        blocked = self.closed_since is None or t - self.closed_since < 300
        valid = (
            fresh
            and all(isfinite(x) for x in (air, target, outside))
            and (top is None or isfinite(top))
        )
        if blocked or not valid or not heat or outside >= 20:
            self.phase = "idle"
            return self.set(t, 0, "door" if blocked else "inhibit")
        if previous_target != target:
            self.phase = "idle"
            if self.opening and target - air < 0.2:
                return self.set(t, 0, "new target satisfied")
        error = target - air
        if error < -0.2 - 1e-8:
            self.phase = "idle"
            return self.set(t, 0, "end above band")
        probe_ready = top is not None and top - air >= self.probe_gap
        if self.phase == "idle":
            if error < 0.20 - 1e-8 or t - self.last_move < 900:
                return None
            self.begin, self.corrected = t, False
            if probe_ready or error < 0.4 - 1e-8:
                self.phase, self.hold_at = "hold", t
                return self.set(t, self.hold_percent, "direct hold")
            self.phase = "boost"
            return self.set(t, 100, "boost")
        if self.phase == "boost":
            age = t - self.begin
            if age >= 2700 or (
                age >= 60 * self.minimum_boost_minutes
                and (top is None or probe_ready or error <= 0.1)
            ):
                self.phase, self.hold_at = "hold", t
                return self.set(
                    t,
                    self.hold_percent,
                    "timeout hold"
                    if age >= 2700
                    else "timed hold"
                    if top is None
                    else "probe hold"
                    if probe_ready
                    else "near-target hold",
                )
        elif not self.corrected and t - self.begin >= 3600 and t - self.hold_at >= 1800:
            if abs(error) > 0.1 + 1e-8:
                self.corrected = True
                return self.set(
                    t,
                    max(0, min(100, self.opening + (4 if error > 0 else -4))),
                    "correction",
                )
        return None

    def set(self, t, opening, reason):
        if self.opening == opening:
            return None
        self.last_move, self.opening = t, opening
        return reason
