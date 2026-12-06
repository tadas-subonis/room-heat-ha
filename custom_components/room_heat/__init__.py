from homeassistant.const import Platform

from .runtime import Room

PLATFORMS = [Platform.CLIMATE, Platform.SELECT]


async def async_setup_entry(hass, entry):
    if "valves" not in entry.data:
        from homeassistant.exceptions import ConfigEntryError

        raise ConfigEntryError(
            "Reconfigure this legacy room to select its sensors and valves."
        )
    room = Room(hass, entry)
    await room.load()
    entry.runtime_data = room
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    room.listen()
    return True


async def async_unload_entry(hass, entry):
    room = entry.runtime_data
    await room.stop()
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not ok:
        room.listen()
    return ok
