"""Device-free commissioning harness for the exact native writer and decision loop."""

import asyncio
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "room_heat"


def module(name, **attrs):
    m = ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


def load(name):
    spec = importlib.util.spec_from_file_location(
        "room_heat." + name, ROOT / (name + ".py")
    )
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


class Store:
    def __init__(self, *args):
        self.data = None

    async def async_save(self, data):
        self.data = data

    async def async_load(self):
        return self.data


class State:
    def __init__(self, value, **attrs):
        self.state = str(value)
        self.attributes = {
            "temperature_unit": "°C",
            "unit_of_measurement": "°C",
            **attrs,
        }
        self.last_changed = self.last_reported = datetime.fromtimestamp(
            100, timezone.utc
        )


class Commission(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = sys.modules.copy()
        module("room_heat", __path__=[str(ROOT)])
        module("homeassistant", __path__=[])
        module("homeassistant.exceptions", HomeAssistantError=ValueError)
        module("homeassistant.core", callback=lambda fn: fn)
        registry = module(
            "homeassistant.helpers.entity_registry",
            async_get=lambda hass: hass.registry,
        )
        module("homeassistant.helpers", __path__=[], entity_registry=registry)
        module(
            "homeassistant.helpers.event",
            async_track_state_change_event=Mock(),
            async_track_time_interval=Mock(),
        )
        module("homeassistant.helpers.storage", Store=Store)
        load("const")
        load("policy")
        cls.r = load("runtime")

    @classmethod
    def tearDownClass(cls):
        for key in list(sys.modules):
            if key == "homeassistant" or key.startswith(
                ("homeassistant.", "room_heat")
            ):
                if key in cls.original:
                    sys.modules[key] = cls.original[key]
                else:
                    del sys.modules[key]

    async def asyncSetUp(self):
        r = self.r
        r.ROOM, r.TOP, r.DOOR = "sensor.air", "sensor.surface", "binary_sensor.window"
        r.LEGACY, r.WEATHER = ["automation.old_writer"], "weather.outside"
        self.data = {
            "name": "Studio",
            "thermometer": r.ROOM,
            "probe": r.TOP,
            "door": r.DOOR,
            "outdoor": r.WEATHER,
            "legacy": r.LEGACY,
            "valves": [],
        }
        r.HEADS = []
        for label, mapping in (("a", "complementary"), ("b", "matching")):
            head = (
                f"number.{label}_opening",
                f"number.{label}_closing",
                f"climate.{label}",
                f"switch.{label}_external",
                f"switch.{label}_adaptive",
            )
            r.HEADS.append(head)
            self.data["valves"].append(
                dict(
                    zip(
                        ("opening", "closing", "climate", "external", "adaptive"), head
                    ),
                    mapping=mapping,
                )
            )
        self.now = 2000
        self.calls = []
        states = {k: State("off") for k in r.LEGACY}
        states.update(
            {
                r.ROOM: State(23.6),
                r.TOP: State(38),
                r.DOOR: State("off"),
                r.WEATHER: State("cloudy", temperature=0),
            }
        )
        for i, (a, b, c, s, d) in enumerate(r.HEADS):
            p, q = 19, 81 if i == 0 else 19
            states.update(
                {
                    a: State(p),
                    b: State(q),
                    c: State("heat", temperature=23.5),
                    s: State("off"),
                    d: State("off"),
                }
            )
        incumbent = SimpleNamespace(
            disabled_by="user", state=SimpleNamespace(value="not_loaded")
        )
        self.hass = SimpleNamespace(
            states=states,
            registry=SimpleNamespace(
                async_get=lambda k: SimpleNamespace(config_entry_id="new")
            ),
            config_entries=SimpleNamespace(async_get_entry=lambda _: incumbent),
            async_create_task=asyncio.create_task,
        )

        async def service(domain, action, args, blocking):
            self.calls.append((domain, action, args))
            if "entity_id" not in args:
                return
            state = states[args["entity_id"]]
            if action == "set_temperature":
                state.attributes["temperature"] = args["temperature"]
            else:
                state.state = str(args.get("value", args.get("hvac_mode", "off")))

        self.hass.services = SimpleNamespace(async_call=service)
        self.entry = SimpleNamespace(entry_id="new", data=self.data)
        self.room = r.Room(self.hass, self.entry)
        self.room.entity = SimpleNamespace(entity_id="climate.room")
        self.hass.config = SimpleNamespace(units=SimpleNamespace(temperature_unit="°C"))
        self.room.stopped = False
        from unittest.mock import patch

        clock = patch.object(r, "time", SimpleNamespace(time=lambda: self.now))
        clock.start()
        self.addCleanup(clock.stop)

    async def tick(self):
        self.room.wake()
        await self.room.task

    async def test_observe_handoff_refresh_and_single_correction(self):
        await self.tick()
        self.assertFalse(self.calls)
        await self.room.set_authority("Active")
        self.assertEqual(self.room.policy.opening, 19)
        await self.tick()
        self.assertFalse(self.calls)
        self.now += 3610
        self.hass.states[self.r.ROOM] = State(23.3)
        for k in (self.r.ROOM, self.r.TOP):
            self.hass.states[k].last_reported = datetime.fromtimestamp(
                self.now, timezone.utc
            )
        await self.tick()
        self.assertEqual(self.room.matched(), 23)
        count = len(self.calls)
        await self.tick()
        self.assertEqual(len(self.calls), count)
        restored = self.r.Room(self.hass, self.entry)
        restored.store = self.room.store
        await restored.load()
        self.assertTrue(restored.policy.corrected)
        self.assertEqual(restored.policy.opening, 23)

    async def test_stale_unavailable_door_and_recovery(self):
        await self.room.set_authority("Active")
        self.hass.states[self.r.ROOM] = State("unavailable")
        self.now = 4615
        await self.tick()
        self.assertEqual(self.room.status, "paused")
        self.assertEqual(self.room.matched(), 0)
        self.hass.states[self.r.DOOR].state = "on"
        await self.tick()
        self.assertEqual(self.room.matched(), 0)
        self.hass.states[self.r.DOOR].state = "off"
        await self.tick()
        self.now += 299
        await self.tick()
        self.assertEqual(self.room.status, "paused")
        self.now += 1
        for key, val in ((self.r.ROOM, 22), (self.r.TOP, 23)):
            self.hass.states[key] = State(val)
            self.hass.states[key].last_reported = datetime.fromtimestamp(
                self.now, timezone.utc
            )
        await self.tick()
        self.assertEqual(self.room.status, "direct")
        self.assertEqual(self.room.matched(), self.room.policy.opening)

    async def test_quiet_sensor_and_missing_valve_do_not_trigger_handoff(self):
        await self.room.set_authority("Active")
        self.now = 9000
        self.hass.states[self.r.ROOM] = State(self.room.target)
        await self.tick()
        self.assertEqual(self.room.status, "direct")
        self.assertEqual(self.room.matched(), 19)
        self.hass.states[self.r.HEADS[0][0]].state = "unavailable"
        await self.tick()
        self.assertEqual(self.room.status, "direct")
        self.assertFalse(any(c[0] == "number" for c in self.calls))
        self.hass.states[self.r.TOP].state = "unavailable"
        await self.tick()
        self.assertEqual(self.room.status, "paused")
        self.assertEqual(self.room.num(self.r.HEADS[1][0]), 0)

    async def test_conflicting_writer_and_partial_readback(self):
        await self.room.set_authority("Active")
        self.hass.states[self.r.LEGACY[0]].state = "on"
        self.hass.states[self.r.HEADS[0][0]].state = "17"
        await self.tick()
        self.assertEqual(self.room.status, "ownership inhibited")
        self.assertFalse(any(c[0] == "number" for c in self.calls))
        self.hass.states[self.r.LEGACY[0]].state = "off"
        await self.tick()
        self.assertEqual(self.room.matched(), 19)
        self.assertEqual(sum(c[0] == "number" for c in self.calls), 1)

    async def test_cold_start_reduction_and_probe_loss(self):
        for i, head in enumerate(self.r.HEADS):
            a, b = 0, 100 if i == 0 else 0
            self.hass.states[head[0]].state = str(a)
            self.hass.states[head[1]].state = str(b)
        self.hass.states[self.r.ROOM].state = "22.3"
        self.hass.states[self.r.TOP].state = "22.6"
        await self.room.set_authority("Active")
        self.assertEqual(self.room.matched(), 100)
        self.now += 15 * 60 + 9
        self.hass.states[self.r.ROOM].state = "22.5"
        self.hass.states[self.r.TOP].state = "35.1"
        await self.tick()
        self.assertEqual(self.room.matched(), 16)
        self.hass.states[self.r.TOP].state = "unavailable"
        await self.tick()
        self.assertEqual(self.room.status, "paused")
        self.assertEqual(self.room.matched(), 0)
        self.hass.states[self.r.TOP].state = "35.1"
        self.now += 901
        await self.tick()
        self.assertEqual(self.room.status, "direct")
        self.assertEqual(self.room.matched(), 16)

    async def test_optional_inputs_and_tuning(self):
        self.entry.data = {
            **self.data,
            "door": None,
            "probe": None,
            "minimum_boost_minutes": 5,
            "hold_percent": 27,
            "maximum": 23,
        }
        room = self.r.Room(self.hass, self.entry)
        room.entity = self.room.entity
        room.stopped = False
        for valve in room.heads:
            opening, closing = valve.limits(0)
            self.hass.states[valve.opening] = State(opening)
            self.hass.states[valve.closing] = State(closing)
        self.hass.states[self.r.ROOM] = State(68, unit_of_measurement="°F")
        self.assertAlmostEqual(room.air(), 20)
        await room.set_authority("Active")
        self.assertEqual(room.matched(), 100)
        self.now += 300
        room.wake()
        await room.task
        self.assertEqual(room.matched(), 27)
        with self.assertRaises(ValueError):
            await room.set_target(24, None)

    async def test_changed_configuration_starts_in_observe(self):
        await self.room.set_authority("Active")
        self.entry.data = {**self.data, "maximum": 18}
        restored = self.r.Room(self.hass, self.entry)
        restored.store = self.room.store
        await restored.load()
        self.assertEqual(restored.authority, "Observe")
        self.assertEqual(restored.target, 18)

    async def test_day_night_off_and_demotion(self):
        await self.room.set_authority("Active")
        await self.room.set_target(21, None)
        self.assertEqual(self.room.matched(), 0)
        self.assertEqual(self.room.target, 21)
        self.now += 901
        self.hass.states[self.r.ROOM].state = "23.1"
        await self.room.set_target(23.5, None)
        self.assertEqual(self.room.matched(), 16)
        await self.room.set_target(23.75, None)
        self.assertEqual(self.room.target, 23.75)
        for head in self.r.HEADS:
            self.assertEqual(self.room.num(head[2], "temperature"), 24)
        command_count = len(self.calls)
        await self.tick()
        self.assertEqual(len(self.calls), command_count)
        await self.room.set_target(None, False)
        self.assertEqual(self.room.matched(), 0)
        await self.room.set_authority("Observe")
        count = len(self.calls)
        await self.tick()
        self.assertEqual(len(self.calls), count)


if __name__ == "__main__":
    unittest.main()
