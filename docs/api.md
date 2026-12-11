# Home Assistant API

[Back to Room Heat](../README.md) · [Scheduling example](../README.md#schedule-the-room)

Each room exposes a `climate` entity for the target and mode, and a `select` entity for command authority.

| Action | Target and data | Method HA calls |
| --- | --- | --- |
| `climate.set_temperature` | Room thermostat · `temperature: 21` on a Celsius installation | `Thermostat.async_set_temperature(**kwargs)` updates the room target. |
| `climate.set_hvac_mode` | Room thermostat · `hvac_mode: heat` or `"off"` | `Thermostat.async_set_hvac_mode(hvac_mode)` enables heat or requests a pause. |
| `select.select_option` | Room authority selector · `option: Active` or `Observe` | `Authority.async_select_option(option)` changes authority. Active requires ownership and consistent valve readbacks. |

## What happens after a call

1. **Evaluate.** A target or mode change wakes the room controller. HA also invokes callbacks registered with `async_track_state_change_event` for configured inputs and valve readbacks, and `async_track_time_interval` every five seconds.
2. **Command the heads.** In Active mode with ownership confirmed, Room Heat calls `hass.services.async_call` for mismatched settings. It uses `number.set_value` for valve limits, `climate.set_hvac_mode` and `climate.set_temperature` for physical heads, and `switch.turn_off` for configured adaptive or external-sensing switches. Observe only calculates demand.
3. **Publish state.** Both entities subscribe in `async_added_to_hass`. After evaluation, `async_write_ha_state` publishes the result. HA reads thermostat properties `native_current_temperature`, `native_target_temperature`, `hvac_mode`, `hvac_action` and `extra_state_attributes`. The selector reports `current_option`. [Thermostat implementation](../custom_components/room_heat/climate.py) · [Authority selector](../custom_components/room_heat/select.py)

## How HA loads a room

- **Configure.** HA opens `async_step_user` for room settings and submits each valve form to `async_step_valve`. **Reconfigure** enters through `async_step_reconfigure`. [Setup flow](../custom_components/room_heat/config_flow.py)
- **Load.** HA calls `async_setup_entry(hass, entry)`. Room Heat restores saved state, forwards setup to the climate and select platforms, then starts listening. Each platform registers its entity through `async_add_entities`.
- **Unload.** HA calls `async_unload_entry(hass, entry)`. Room Heat removes listeners, waits for pending evaluation, saves state and unloads both platforms. [Entry lifecycle](../custom_components/room_heat/__init__.py)

## Tests

Run `python -m unittest discover -s tests -v` from the repository root.
