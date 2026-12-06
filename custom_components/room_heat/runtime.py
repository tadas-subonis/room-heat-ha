"""Serialized room controller. Observe mode has no device write path."""

import asyncio
import copy
from dataclasses import asdict
from datetime import timedelta
import logging
import math
import time

from homeassistant.exceptions import HomeAssistantError
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store

from .const import DOMAIN, RoomConfig
from .policy import Controller

LOG = logging.getLogger(__name__)


class Room:
    def __init__(self, hass, entry):
        self.hass, self.entry = hass, entry
        self.room_id = entry.data.get("legacy_id", entry.entry_id)
        self.config = RoomConfig.from_data(
            {k: v for k, v in entry.data.items() if k != "legacy_id"}
        )
        self.heads = self.config.valves
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.authority = "Observe"
        self.target, self.heat = min(23.5, self.config.maximum), True
        self.policy = self.new_policy()
        self.reason, self.status = "startup", "observing"
        self.entity = None
        self.listeners = set()
        self.unsub = []
        self.task = None
        self.dirty = False
        self.stopped = True
        self.pending = {}
        self.confirmed = None
        self.alert = ""
        self.saved = None
        self.edits = []
        self.cycle = None
        self.misses = 0
        self.recent = []
        self.generation = 0

    def state(self, key):
        s = self.hass.states.get(key)
        return s.state if s else "unknown"

    def num(self, key, attr=None):
        s = self.hass.states.get(key)
        try:
            v = float(s.attributes.get(attr) if attr else s.state)
            return v if math.isfinite(v) else None
        except (AttributeError, TypeError, ValueError):
            return None

    def new_policy(self, **state):
        return Controller(
            **{
                **state,
                "hold_percent": self.config.hold_percent,
                "minimum_boost_minutes": self.config.minimum_boost_minutes,
                "probe_gap": self.config.probe_gap,
            }
        )

    def temperature(self, key, attr=None):
        state = self.hass.states.get(key)
        if not state or state.state in ("unknown", "unavailable"):
            return None
        value = self.num(key, attr)
        unit = state.attributes.get(
            "temperature_unit" if attr else "unit_of_measurement"
        )
        if value is None:
            return None
        if unit == "°F":
            return (value - 32) * 5 / 9
        return value if unit == "°C" else None

    def air(self):
        return self.temperature(self.config.thermometer)

    def snapshot(self):
        return {
            name: getattr(self, name)
            for name in (
                "authority",
                "target",
                "heat",
                "reason",
                "edits",
                "cycle",
                "misses",
                "recent",
            )
        } | {"policy": asdict(self.policy), "configuration": self.entry.data.copy()}

    async def save(self):
        data = self.snapshot()
        if data != self.saved:
            data = copy.deepcopy(data)
            await self.store.async_save(data)
            self.saved = data

    async def load(self):
        data = await self.store.async_load() or {}
        for key in (
            "authority",
            "target",
            "heat",
            "reason",
            "edits",
            "cycle",
            "misses",
            "recent",
        ):
            if key in data:
                setattr(self, key, data[key])
        self.policy = self.new_policy(**data.get("policy", {}))
        self.target = min(self.config.maximum, self.target)
        if data.get("configuration") != dict(self.entry.data):
            self.authority = "Observe"
            self.policy = self.new_policy()
            self.cycle = None
        # A door that changed while Core was offline must serve the closing delay.
        self.closed_clock(time.time())

    def closed_clock(self, now):
        if not self.config.door:
            self.policy.closed_since = now - 300
            return
        s = self.hass.states.get(self.config.door)
        self.policy.closed_since = (
            min(now, s.last_changed.timestamp()) if s and s.state == "off" else None
        )

    def subscribe(self, fn):
        self.listeners.add(fn)
        return lambda: self.listeners.discard(fn)

    def listen(self):
        self.stopped = False
        watched = {self.config.thermometer, self.config.outdoor, *self.config.legacy}
        watched.update(key for key in (self.config.probe, self.config.door) if key)
        for valve in self.heads:
            watched.update(valve.entities())

        @callback
        def changed(event):
            self.wake()

        @callback
        def timer(_):
            self.wake()

        self.unsub = [
            async_track_state_change_event(self.hass, watched, changed),
            async_track_time_interval(self.hass, timer, timedelta(seconds=5)),
        ]
        self.wake()

    async def stop(self):
        self.stopped = True
        for unsub in self.unsub:
            unsub()
        self.unsub.clear()
        if self.task:
            await self.task
        await self.save()

    def wake(self):
        self.dirty = True
        if not self.stopped and (self.task is None or self.task.done()):
            self.task = self.hass.async_create_task(self.run())

    def ownership(self):
        if not self.entity:
            return False
        reg = er.async_get(self.hass).async_get(self.entity.entity_id)
        return bool(
            reg
            and reg.config_entry_id == self.entry.entry_id
            and all(self.state(key) == "off" for key in self.config.legacy)
        )

    def matched(self):
        percent = self.num(self.heads[0].opening)
        if percent is None or not 0 <= percent <= 100 or not percent.is_integer():
            return None
        for valve in self.heads:
            if (self.num(valve.opening), self.num(valve.closing)) != valve.limits(
                percent
            ):
                return None
        return int(percent)

    async def set_authority(self, mode):
        if mode not in ("Active", "Observe"):
            raise HomeAssistantError("Unknown authority")
        if mode == self.authority:
            return
        if mode == "Active":
            p = self.matched()
            if not self.ownership() or p is None:
                raise HomeAssistantError(
                    "Check the room thermostat, turn off conflicting writers and align all valve limits with the selected mappings"
                )
            now = time.time()
            self.policy = self.new_policy(
                opening=p,
                phase="hold" if p else "idle",
                target=self.target,
                begin=now,
                hold_at=now,
                last_move=now if p else -1e12,
            )
            self.closed_clock(now)
            self.reason = "adopted confirmed opening"
        self.authority = mode
        self.generation += 1
        self.pending.clear()
        self.wake()
        if self.task:
            await self.task
        await self.save()

    async def set_target(self, temp, heat):
        if temp is not None:
            if not math.isfinite(temp) or not 5 <= temp <= self.config.maximum:
                raise HomeAssistantError(
                    f"Target must be between 5 and {self.config.maximum} °C"
                )
            new = round(temp * 4) / 4
            if new != self.target:
                self.edits = (self.edits + [[int(time.time()), self.target, new]])[-20:]
                self.target = new
                self.cycle = None
        if heat is not None:
            self.heat = heat
        self.generation += 1
        self.wake()
        if self.task:
            await self.task

    def decide(self, now):
        door = self.state(self.config.door) if self.config.door else "off"
        air = self.air()
        top = self.temperature(self.config.probe) if self.config.probe else None
        weather = self.config.outdoor.startswith("weather.")
        out = self.temperature(self.config.outdoor, "temperature" if weather else None)
        valid = (
            air is not None
            and (self.config.probe is None or top is not None)
            and out is not None
        )
        old_pct = self.policy.opening
        reason = self.policy.decide(
            now,
            air if air is not None else math.nan,
            top,
            self.target,
            door,
            self.heat,
            valid,
            out if out is not None else math.nan,
        )
        paused = (
            self.policy.closed_since is None or now - self.policy.closed_since < 300
        )
        stop = paused or not self.heat or (out is not None and out >= 20)
        status = "paused" if stop or not valid else "direct"
        if reason:
            self.reason = reason
        if self.authority == "Active":
            self.track_comfort(now, status, reason, old_pct)
        return status

    def track_comfort(self, now, status, reason, old_pct):
        if status != "direct":
            self.cycle = None
            return
        if not self.cycle and old_pct == 0 and reason in ("boost", "direct hold"):
            self.cycle = {
                "start": now,
                "seen": 0,
                "failed": False,
                "gap": False,
                "last": now,
            }
        c = self.cycle
        if not c:
            return
        age = now - c["start"]
        reported = self.hass.states.get(
            self.config.thermometer
        ).last_reported.timestamp()
        if age >= 2700 and reported >= c["start"] + 2700 and reported > c["last"]:
            c["gap"] |= reported - max(c["last"], c["start"] + 2700) > 1800
            c["last"] = reported
            c["seen"] += 1
            c["failed"] |= abs(self.air() - self.target) > 0.20001
        if age >= 14400:
            result = (
                "inconclusive"
                if c["gap"] or not c["seen"] or now - c["last"] > 1800
                else "miss"
                if c["failed"]
                else "pass"
            )
            self.recent = (self.recent + [[int(c["start"]), result]])[-6:]
            self.misses = self.misses + 1 if result == "miss" else 0
            self.cycle = None

    def actions(self, status):
        for valve in self.heads:
            climate = valve.climate
            p, s = valve.limits(0 if status == "paused" else self.policy.opening)
            # Issue both closure fields first on a pause. A reachable climate
            # can also be turned off when one of its position fields is offline.
            if status == "paused":
                yield climate, "off", "climate", "set_hvac_mode", {"hvac_mode": "off"}
            yield valve.closing, s, "number", "set_value", {"value": s}
            yield valve.opening, p, "number", "set_value", {"value": p}
            for switch in (valve.adaptive, valve.external):
                if switch:
                    yield switch, "off", "switch", "turn_off", {}
            if status != "paused":
                yield climate, "heat", "climate", "set_hvac_mode", {"hvac_mode": "heat"}
                head_target = round(self.target * 2) / 2
                service_target = head_target
                if self.hass.config.units.temperature_unit == "°F":
                    service_target = round(head_target * 9 / 5 + 32, 2)
                yield (
                    climate,
                    head_target,
                    "climate",
                    "set_temperature",
                    {"temperature": service_target},
                )

    async def run(self):
        try:
            while self.dirty and not self.stopped:
                self.dirty = False
                now = time.time()
                if self.authority == "Observe":
                    self.decide(now)
                    self.status = "observing"
                elif not self.ownership():
                    self.status = "ownership inhibited"
                else:
                    self.status = self.decide(now)
                    await self.save()
                    if (
                        self.dirty
                        or self.stopped
                        or self.authority != "Active"
                        or not self.ownership()
                    ):
                        continue
                    await self.reconcile(now)
                self.confirmed = self.matched()
                await self.save()
                for notify in tuple(self.listeners):
                    notify()
                if self.authority == "Active":
                    await self.notify()
        except Exception:
            LOG.exception("Room Heat evaluation failed; retry on next event")

    async def reconcile(self, now):
        needed = set()
        command = None
        for key, want, domain, service, args in self.actions(self.status):
            tag = (key, service)
            actual = (
                self.temperature(key, "temperature")
                if service == "set_temperature"
                else self.num(key)
                if domain == "number"
                else self.state(key)
            )
            if actual == want or (
                service == "set_temperature"
                and actual is not None
                and abs(actual - want) < 0.06
            ):
                continue
            needed.add(tag)
            if self.state(key) in ("unknown", "unavailable"):
                continue
            last_want, when, n = self.pending.get(tag, (None, 0, 0))
            if last_want != want:
                n, when = 0, 0
            if command is None and now - when >= min(300, 10 * 2 ** min(n, 5)):
                command = tag, want, n, domain, service, {"entity_id": key, **args}
        self.pending = {k: v for k, v in self.pending.items() if k in needed}
        if command:
            tag, want, n, domain, service, args = command
            self.pending[tag] = (want, now, n + 1)
            try:
                await asyncio.wait_for(
                    self.hass.services.async_call(domain, service, args, blocking=True),
                    15,
                )
            except (TimeoutError, HomeAssistantError) as exc:
                LOG.warning("Readback required after %s: %s", tag, exc)
            self.dirty = True

    async def notify(self):
        fault = self.status if self.status == "ownership inhibited" else ""
        if any(v[2] >= 3 for v in self.pending.values()):
            fault += " Unconfirmed valve settings"
        if self.misses >= 2:
            fault += " Two consecutive comfort misses"
        if fault != self.alert:
            self.alert = fault
            service = "create" if fault else "dismiss"
            args = {"notification_id": f"room_heat_{self.room_id}"}
            if fault:
                args.update(title=f"{self.config.name} heating", message=fault.strip())
            await self.hass.services.async_call(
                "persistent_notification", service, args, blocking=True
            )

    def attributes(self):
        now = time.time()
        return {
            "authority": self.authority,
            "controller_status": self.status,
            "phase": self.policy.phase,
            "requested_opening": self.policy.opening,
            "confirmed_opening": self.confirmed,
            "valve_settings": [
                [self.num(v.opening), self.num(v.closing)] for v in self.heads
            ],
            "reason": self.reason,
            "correction_used": self.policy.corrected,
            "window_detection": bool(self.config.door),
            "door_open": self.policy.closed_since is None
            or now - self.policy.closed_since < 300,
            "comfort_cycles": self.recent,
            "target_edits": self.edits,
        }
