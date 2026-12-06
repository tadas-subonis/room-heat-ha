"""Set up a room and map the controls exposed by each radiator valve."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import entity_registry as er, selector

from .const import DOMAIN, Valve


def entity(domain, multiple=False, device_class=None):
    config = {"domain": domain, "multiple": multiple}
    if device_class:
        config["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**config))


def numeric(low, high, step=1):
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low, max=high, step=step, mode=selector.NumberSelectorMode.BOX
        )
    )


ROOM_SCHEMA = vol.Schema(
    {
        vol.Required("name"): str,
        vol.Required("thermometer"): entity("sensor", device_class="temperature"),
        vol.Required("outdoor"): entity(["sensor", "weather"]),
        vol.Optional("door"): entity("binary_sensor"),
        vol.Optional("probe"): entity("sensor", device_class="temperature"),
        vol.Optional("legacy"): entity(
            ["automation", "switch", "script"], multiple=True
        ),
        vol.Required("maximum", default=30): numeric(5, 30),
        vol.Required("hold_percent", default=16): numeric(1, 99),
        vol.Required("probe_gap", default=12): numeric(1, 40, 0.5),
        vol.Required("minimum_boost_minutes", default=15): numeric(1, 45),
    }
)

VALVE_SCHEMA = vol.Schema(
    {
        vol.Required("climate"): entity("climate"),
        vol.Required("opening"): entity("number"),
        vol.Required("closing"): entity("number"),
        vol.Required("mapping", default="complementary"): vol.In(
            {
                "complementary": "Complementary (closing = 100 − opening)",
                "matching": "Matching (closing = opening)",
            }
        ),
        vol.Optional("external"): entity("switch"),
        vol.Optional("adaptive"): entity("switch"),
        vol.Required("add_another", default=False): bool,
    }
)


class RoomHeatFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self):
        self.previous = None
        self.room = {}
        self.valves = []

    async def async_step_reconfigure(self, user_input=None):
        self.previous = self._get_reconfigure_entry()
        if (
            getattr(getattr(self.previous, "runtime_data", None), "authority", None)
            == "Active"
        ):
            return self.async_abort(reason="active")
        return await self.async_step_user(user_input)

    async def async_step_user(self, user_input=None):
        if user_input is None:
            defaults = self.previous.data if self.previous else {}
            return self.async_show_form(
                step_id="user",
                data_schema=self.add_suggested_values_to_schema(ROOM_SCHEMA, defaults),
            )
        if not user_input["name"].strip():
            return self.async_show_form(
                step_id="user",
                errors={"name": "required"},
                data_schema=self.add_suggested_values_to_schema(
                    ROOM_SCHEMA, user_input
                ),
            )
        self.room = {**user_input, "name": user_input["name"].strip()}
        self.room["hold_percent"] = int(self.room["hold_percent"])
        return await self.async_step_valve()

    async def async_step_valve(self, user_input=None):
        errors = {}
        previous = self.previous.data.get("valves", []) if self.previous else []
        index = len(self.valves)
        defaults = (
            dict(previous[index], add_another=index + 1 < len(previous))
            if index < len(previous)
            else {}
        )
        if user_input is not None:
            data = dict(user_input)
            more = data.pop("add_another")
            valves = [*self.valves, data]
            used = set()
            for entry in self._async_current_entries():
                if self.previous and entry.entry_id == self.previous.entry_id:
                    continue
                for item in entry.data.get("valves", []):
                    used.update(Valve(**item).entities())
            registry = er.async_get(self.hass)
            for item in valves:
                registered = registry.async_get(item["climate"])
                if registered and registered.platform == DOMAIN:
                    errors["base"] = "virtual_valve"
                    break
                ids = Valve(**item).entities()
                if len(ids) != len(item) - 1 or ids & used:
                    errors["base"] = "duplicate_valve"
                    break
                used.update(ids)
            if not errors:
                self.valves = valves
                if more:
                    return await self.async_step_valve()
                result = {**self.room, "valves": valves}
                if self.previous:
                    if legacy_id := self.previous.data.get(
                        "legacy_id", self.previous.data.get("room")
                    ):
                        result["legacy_id"] = legacy_id
                    loaded = getattr(self.previous, "runtime_data", None)
                    if loaded and loaded.authority == "Active":
                        return self.async_abort(reason="active")
                    return self.async_update_reload_and_abort(
                        self.previous, data=result, title=result["name"]
                    )
                return self.async_create_entry(title=result["name"], data=result)
            defaults = user_input
        return self.async_show_form(
            step_id="valve",
            errors=errors,
            data_schema=self.add_suggested_values_to_schema(VALVE_SCHEMA, defaults),
        )
