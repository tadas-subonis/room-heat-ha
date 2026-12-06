"""Configuration shared by the setup flow and room controller."""

from dataclasses import dataclass

DOMAIN = "room_heat"


@dataclass(frozen=True)
class Valve:
    climate: str
    opening: str
    closing: str
    mapping: str
    external: str | None = None
    adaptive: str | None = None

    def limits(self, percent):
        closing = 100 - percent if self.mapping == "complementary" else percent
        return percent, closing

    def entities(self):
        return {
            key
            for key in (
                self.climate,
                self.opening,
                self.closing,
                self.external,
                self.adaptive,
            )
            if key
        }


@dataclass(frozen=True)
class RoomConfig:
    name: str
    thermometer: str
    outdoor: str
    valves: tuple[Valve, ...]
    door: str | None = None
    probe: str | None = None
    legacy: tuple[str, ...] = ()
    maximum: int = 30
    hold_percent: int = 16
    probe_gap: float = 12
    minimum_boost_minutes: int = 15

    @classmethod
    def from_data(cls, data):
        return cls(**{**data, "valves": tuple(Valve(**v) for v in data["valves"])})
