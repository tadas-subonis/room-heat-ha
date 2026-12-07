# Room Heat for Home Assistant

Control all radiators in a room from one thermometer and one target. Room Heat opens the valves wide for a cold start, then reduces their opening while the hot radiators continue warming the room.

## Install

Requires **Home Assistant Core 2026.11 or newer**.

1. [Add Room Heat to HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=tadas-subonis&repository=room-heat-ha&category=integration), choose **Download**, then restart Home Assistant.
2. Open **Settings → Devices & services → Add integration → Room Heat**. [Open setup](https://my.home-assistant.io/redirect/config_flow_start/?domain=room_heat)

**Manual install.** Extract `custom_components/room_heat` from the [repository ZIP](https://github.com/tadas-subonis/room-heat-ha/archive/refs/heads/master.zip) into your configuration’s `custom_components` folder. Restart and follow step 2.

## Set up a room

- **Required per room.** A room thermometer and an outdoor temperature sensor or weather entity. Both °C and °F are supported.
- **Required per valve.** A Heat/Off thermostat accepting 0.5 °C setpoints, plus writable opening and closing limits covering 0–100% in one-point steps. Originally developed with SONOFF TRVZB and TRV-ZBT heads on ZHA.
- **Optional.** A radiator surface probe, a window contact, competing-writer guards, and switches for Room Heat to disable adaptive or external-sensing modes.

1. Create one entry per room. Add each valve and choose its closing convention from the table.
2. Start in **Observe**. Set a target and check the thermostat’s phase, reason and requested opening. Observe sends no valve commands.
3. Save the original valve settings, disable other writers and align all heads at a known opening. For a closed start, use the last column below. When `confirmed_opening` reads 0, select **Active**.

| Valve convention | Opening / closing at 16% demand | Closed start |
| --- | --- | --- |
| Complementary | 16 / 84 | 0 / 100 |
| Matching | 16 / 16 | 0 / 0 |

## How the integration chooses an opening

The controller checks sensor changes and runs every five seconds. **Shortfall** means target minus room temperature. The diagram uses default settings.

```mermaid
flowchart TD
    A["Idle: shortfall ≥ 0.2 °C and ≥ 15 min since last opening change"] --> B{"Shortfall < 0.4 °C or probe ≥ 12 °C above room?"}
    B -->|Yes| H["Hold at 16%"]
    B -->|No| C["Boost at 100%"]
    C -->|"After 15 min: no probe, warm probe, or shortfall ≤ 0.1 °C"| H
    C -->|"At 45 min regardless"| H
```

- **Fine adjustment.** After ≥60 minutes in the cycle and ≥30 minutes at hold, adjust once by four percentage points if the room is more than 0.1 °C from target. Open further if cold, close further if warm.
- **Close.** More than 0.2 °C above target closes the valves. A target change reassesses demand immediately.
- **Pause.** Heat off, outdoor temperature ≥20 °C, a missing required reading, or an open or unknown window contact requests 0% and switches reachable heads off. After the window closes, wait five continuous minutes.
- **Tune per room.** Hold opening, warm-probe threshold, minimum boost duration and maximum target.

### Example valve cycle

**Worked cycle.** Target 21 °C, default settings, Active control. The window starts closed and the room is eligible to heat. Times and readings are illustrative.

| Time | Room / probe | Decision | Requested at every head |
| --- | --- | --- | --- |
| 07:00 | 20.4 / 25 °C | Shortfall 0.6 °C, radiator only 4.6 °C warmer. Start boost. | 100%, Heat |
| 07:15 | 20.7 / 33 °C | Minimum boost time reached. The 12.3 °C gap signals a warm radiator. Reduce early. | 16%, Heat |
| 07:35 | 21.3 / 32 °C | Room is 0.3 °C above target. Close the valves. | 0%, Heat |
| 07:55 | 20.8 / 28 °C | Shortfall reaches 0.2 °C and 20 minutes have passed since closure. Restart directly at hold. | 16%, Heat |
| 08:00 | Window opens | Pause takes priority over room demand. | 0%, Off |

## Heat balance in the offline simulator

The development simulator tracks room air, the interior mass (walls and furnishings), and two radiators. Each equation balances heat entering and leaving one body.

```mermaid
flowchart LR
    W["Supply water"] -->|"Valve opening"| R["Radiators 1 and 2"]
    R -->|"Heat from warm metal"| A["Room air"]
    A <--> M["Walls and furnishings"]
    A <-->|"Envelope and ventilation"| O["Outdoors"]
    P["Other heat gains"] --> A
```

**Radiator** · Water supplies heat through the valve. A warm radiator keeps releasing heat after closure because its temperature still exceeds the room’s.

```math
C_r \frac{dR_i}{dt} = H u_i (T_s-R_i) - G_r(R_i-T_a), \qquad i \in \{1,2\}
```

**Interior mass** · Walls and furnishings absorb heat when the air is warmer and release it when the air cools.

```math
C_m \frac{dT_m}{dt} = G_m(T_a-T_m)
```

**Room air** · Add heat from both radiators, the interior mass, exchange with outdoors and other gains.

```math
C_a \frac{dT_a}{dt} = \sum_{i=1}^{2} G_r(R_i-T_a) + G_m(T_m-T_a) + (G_e+G_v)(T_o-T_a) + P
```

| Symbols | Meaning |
| --- | --- |
| $R_i$, $T_s$, $T_a$, $T_m$, $T_o$ | Radiator, supply water, air, interior mass and outdoor temperatures (°C) |
| $u_i$, $H$ | Valve opening fraction (0–1) and full-open water-to-radiator conductance (W/K) |
| $C_r$, $C_m$, $C_a$ | Heat capacities (J/K). Time is in seconds. |
| $G_r$, $G_m$, $G_e$, $G_v$ | Conductances to room air from radiator, mass, envelope and ventilation (W/K) |
| $P$ | Other heat gains (W) |

An open window increases ventilation. For room volume $V$ (m³), baseline air changes per hour $n_c$, extra open-window rate $n_d$, and contact $D$ (open = 1, closed = 0), the simulator uses

```math
C_a = 1.2 \times 1005 \times V, \qquad G_v = \frac{C_a(n_c + D n_d)}{3600}.
```

### Formulas derived from the heat balances

**Radiator temperature and cooldown.** Hold the opening $u_i$, supply temperature $T_s$ and room temperature $T_a$ constant over one interval. Collecting the terms in $R_i$ gives its equilibrium temperature and response time (seconds):

```math
R_\infty=\frac{H u_i T_s+G_r T_a}{H u_i+G_r},\qquad
\tau_r=\frac{C_r}{H u_i+G_r},\qquad
R_i(t)=R_\infty+[R_i(0)-R_\infty]e^{-t/\tau_r}.
```

At closure, $u_i=0$. The radiator’s excess temperature above room air halves every $(C_r/G_r)\ln 2$ seconds while $T_a$ stays constant.

**Room temperature at a fixed opening.** The offline two-state replay combines both radiators into a heat rate $q$ (°C/h). Time $t$ is now in hours. Let $E$ be the zero-input equilibrium room temperature, $k$ the room loss rate (1/h), $g$ the full-opening gain (°C/h), $u$ the shared opening fraction, and $a=1/\tau$ the radiator response rate (1/h). Its balances are $\dot q=a(gu-q)$ and $\dot T=q-k(T-E)$. Solving the first and substituting it into the second gives:

```math
\begin{aligned}
q(t)&=gu+(q_0-gu)e^{-at},\\
T_\infty&=E+\frac{gu}{k},\\
T(t)&=T_\infty+(T_0-T_\infty)e^{-kt}
       +(q_0-gu)\frac{e^{-at}-e^{-kt}}{k-a}.
\end{aligned}
```

- **Equal rates.** When $k=a$, the fraction in the last term becomes $t e^{-kt}$.
- **Holding opening.** Set $T_\infty=S$ for target $S$. The required opening is $u_h=k(S-E)/g$. A steady target is achievable in this model when $0\le u_h\le1$.
- **Peak after closure.** Set $u=0$. Residual heat decays as $q_0e^{-at}$. If the room initially warms, its peak occurs when $q_0e^{-at}=k[T(t)-E]$, where heat input equals loss.
- **Boost duration for a deadline.** For a deadline $D$, evaluate the solution at full opening for $s$ hours. Carry both final values $(T,q)$ into a second interval at $u_h$ for $D-s$ hours. Solve $T(D;s)=S$ for $s$ by bisection when the endpoints bracket the target.

## Home Assistant API

Each configured room exposes a `climate` entity for temperature and Heat/Off mode, and a `select` entity for command authority. A dashboard, automation or external HA client calls a standard Home Assistant action with the room entity ID. HA routes it to the corresponding Python method.

| Action | Target and data | Method HA calls |
| --- | --- | --- |
| `climate.set_temperature` | Room thermostat · `temperature: 21` on a Celsius installation | `Thermostat.async_set_temperature(**kwargs)` updates the room target. |
| `climate.set_hvac_mode` | Room thermostat · `hvac_mode: heat` or `"off"` | `Thermostat.async_set_hvac_mode(hvac_mode)` enables heat or requests a pause. |
| `select.select_option` | Room authority selector · `option: Active` or `Observe` | `Authority.async_select_option(option)` changes authority. Active requires ownership and consistent valve readbacks. |

Example automation action (replace the example entity ID with your room thermostat):

```yaml
action: climate.set_temperature
target:
  entity_id: climate.studio_room_heat
data:
  temperature: 21
```

### What happens after a call

1. **Evaluate.** A target or mode change wakes the room controller. HA also invokes callbacks registered with `async_track_state_change_event` for configured inputs and valve readbacks, and `async_track_time_interval` every five seconds.
2. **Command the heads.** In Active mode with ownership confirmed, Room Heat calls `hass.services.async_call` for mismatched settings. It uses `number.set_value` for valve limits, `climate.set_hvac_mode` and `climate.set_temperature` for physical heads, and `switch.turn_off` for configured adaptive or external-sensing switches. Observe only calculates demand.
3. **Publish state.** Both entities subscribe in `async_added_to_hass`. After evaluation, `async_write_ha_state` publishes the result. HA reads thermostat properties `native_current_temperature`, `native_target_temperature`, `hvac_mode`, `hvac_action` and `extra_state_attributes`. The selector reports `current_option`. [Thermostat implementation](custom_components/room_heat/climate.py) · [Authority selector](custom_components/room_heat/select.py)

### How HA loads a room

- **Configure.** HA opens `async_step_user` for room settings and submits each valve form to `async_step_valve`. **Reconfigure** enters through `async_step_reconfigure`. [Setup flow](custom_components/room_heat/config_flow.py)
- **Load.** HA calls `async_setup_entry(hass, entry)`. Room Heat restores saved state, forwards setup to the climate and select platforms, then starts listening. Each platform registers its entity through `async_add_entities`.
- **Unload.** HA calls `async_unload_entry(hass, entry)`. Room Heat removes listeners, waits for pending evaluation, saves state and unloads both platforms. [Entry lifecycle](custom_components/room_heat/__init__.py)

## Schedules, diagnostics and recovery

- **Schedule.** Send `climate.set_temperature` to the room thermostat. It accepts 0.25 °C targets and rounds head setpoints to 0.5 °C.
- **Readback.** `requested_opening` is the controller’s demand. `confirmed_opening` means every head reports matching limit settings. Water flow requires a separate measurement.
- **Alerts.** Check for competing writers, unconfirmed commands or repeated comfort misses. Quiet sensors retain their last numeric reading. [Runtime code](custom_components/room_heat/runtime.py)
- **Reconfigure or hand back control.** Select **Observe**. Heads retain their last settings. Restore saved settings before enabling another writer. After upgrading a legacy fixed-room entry, reconfigure its mappings in Observe before activating it.

Run controller tests with `python -m unittest discover -s tests -v`. [Apache License 2.0](LICENSE).
