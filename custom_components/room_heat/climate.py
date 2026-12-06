from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    ClimateEntityFeature,
    HVACMode,
    HVACAction,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.exceptions import HomeAssistantError


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Thermostat(entry.runtime_data)])


class Thermostat(ClimateEntity):
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.25
    _attr_precision = 0.1
    _attr_min_temp = 5
    _attr_max_temp = 30
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE
    _attr_should_poll = False

    def __init__(self, room):
        self.room = room
        self._attr_unique_id = f"room_heat_{room.room_id}_climate"
        self._attr_name = room.config.name + " Room Heat"
        self._attr_max_temp = room.config.maximum

    async def async_added_to_hass(self):
        self.room.entity = self
        self.async_on_remove(self.room.subscribe(self.async_write_ha_state))

    @property
    def native_current_temperature(self):
        return self.room.air()

    @property
    def native_target_temperature(self):
        return self.room.target

    @property
    def hvac_mode(self):
        return HVACMode.HEAT if self.room.heat else HVACMode.OFF

    @property
    def hvac_action(self):
        if not self.room.heat:
            return HVACAction.OFF
        if self.room.status != "direct":
            return None
        return HVACAction.HEATING if self.room.policy.opening else HVACAction.IDLE

    @property
    def extra_state_attributes(self):
        return self.room.attributes()

    async def async_set_hvac_mode(self, hvac_mode):
        if hvac_mode not in self.hvac_modes:
            raise HomeAssistantError("Unsupported mode")
        await self.room.set_target(None, hvac_mode == HVACMode.HEAT)

    async def async_set_temperature(self, **kwargs):
        await self.room.set_target(kwargs[ATTR_TEMPERATURE], None)
