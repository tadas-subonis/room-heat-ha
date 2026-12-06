from homeassistant.components.select import SelectEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Authority(entry.runtime_data)])


class Authority(SelectEntity):
    _attr_options = ["Observe", "Active"]
    _attr_should_poll = False

    def __init__(self, room):
        self.room = room
        self._attr_unique_id = f"room_heat_{room.room_id}_authority"
        self._attr_name = room.config.name + " Room Heat Authority"

    @property
    def current_option(self):
        return self.room.authority

    async def async_select_option(self, option):
        await self.room.set_authority(option)

    async def async_added_to_hass(self):
        self.async_on_remove(self.room.subscribe(self.async_write_ha_state))
