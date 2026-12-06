# Room Heat for Home Assistant

Room Heat turns a separate room thermometer and one or more directly controllable radiator valves into a single room thermostat. It opens the valves wide when a cold room needs heat, then reduces the opening while the hot radiators continue warming the room. All valves in a room follow the same demand. Each room has its own target, sensors and controller.

## Install

Requires Home Assistant Core **2026.11 or newer**. For the HACS route, install and configure HACS first.

1. [Add Room Heat to HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=tadas-subonis&repository=room-heat-ha&category=integration). Alternatively, open **HACS → ⋮ → Custom repositories**, enter `https://github.com/tadas-subonis/room-heat-ha`, choose **Integration** and select **Add**.
2. Open **Room Heat** in HACS, choose **Download**, then restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Room Heat** and follow the room setup below. [Open integration setup](https://my.home-assistant.io/redirect/config_flow_start/?domain=room_heat)

**Manual installation.** Download the repository ZIP from GitHub and extract it. Copy the entire `custom_components/room_heat` folder into your Home Assistant configuration directory. The manifest should end up at `config/custom_components/room_heat/manifest.json`. Restart Home Assistant and follow step 3.

## Hardware and setup

The original controller was developed with SONOFF TRVZB and TRV-ZBT heads exposed through ZHA. Compatibility depends on the entities your device integration exposes. Each head needs a Heat/Off climate entity that accepts half-degree Celsius setpoints and **two writable number entities** for opening and closing limits, each covering 0–100 in one-point steps. A setpoint-only TRV cannot run this model.

1. Name the room. Select the room air thermometer and an outdoor temperature sensor or weather entity. Inputs can report °C or °F. Optionally select a radiator surface probe, a window contact (on means open), and any competing automation, script or switch that must be off during control.
2. For each radiator, select its physical thermostat and both limit controls. Choose its documented closing convention. At 16% demand, **complementary** writes opening 16 and closing 84. **Matching** writes 16 to both. You can also select adaptive-mode and external-sensing switches for Room Heat to turn off. Use **Add another radiator** for additional heads in this room.
3. The room starts in **Observe**. Set the room target and inspect the thermostat attributes for phase, reason, requested opening and confirmed opening. The initial target is 23.5 °C or the configured maximum, whichever is lower. Observe calculates demand without issuing device commands.
4. Before handoff, record each head’s current settings and disable other writers. Set all heads to a common known opening consistent with their mappings. For a closed start, use 0/100 on complementary heads and 0/0 on matching heads. The thermostat’s **confirmed_opening** should read 0. Select **Active** on the room’s authority selector. The controller adopts the confirmed opening and begins reconciling settings.
5. For day/night schedules or a morning boost, have a Home Assistant automation call `climate.set_temperature` on the **room thermostat**. Room Heat accepts quarter-degree targets and rounds the physical head setpoints to half degrees. Add another integration entry for each independent room.

To change sensors, tuning or valves, select **Observe**, then **Reconfigure** on the integration entry. Observe releases command authority and leaves the heads at their last settings. When handing control back to another thermostat, restore the original valve limits, switches, mode and target before enabling that writer.

## How the heating model works

The air thermometer measures comfort. An optional surface probe measures how much warmer the radiator is than the room. This helps the controller distinguish a cold radiator that needs a boost from a hot radiator that can continue delivering heat with a smaller opening. Without a probe, elapsed time determines when boost ends.

### Heat balance in the offline simulator

The two-radiator simulator used during development tracks four temperatures: room air $T_a$, walls and furnishings combined into one effective mass $T_m$, and each radiator $R_1, R_2$. Each equation expresses the same balance: heat capacity times the rate of temperature change equals the net heat entering that body. Time is in seconds, capacities $C$ in J/K, conductances $G$ and $H$ in W/K, and heat flows in watts.

$$
C_r \frac{dR_i}{dt} = H u_i (T_s-R_i) - G_r(R_i-T_a), \qquad i=1,2
$$

The first term is heat from supply water at temperature $T_s$. The simulator takes the reported opening percentage divided by 100 as $u_i$ and assumes water-to-radiator conductance increases linearly with it. Both radiators use the same coefficients. The second term is heat delivered to the air. When the valve closes, $u_i=0$. A radiator at 40 °C in a 20 °C room still delivers $20 G_r$ watts at that instant, and this contribution falls as the temperature gap shrinks.

$$
C_m \frac{dT_m}{dt} = G_m(T_a-T_m)
$$

$$
C_a \frac{dT_a}{dt} =
\sum_{i=1}^{2} G_r(R_i-T_a) + G_m(T_m-T_a)
+ (G_e+G_v)(T_o-T_a) + P
$$

The room gains heat from the radiators, exchanges heat with the interior mass, and exchanges heat with the outdoors at $T_o$ through the building envelope ($G_e$) and ventilation ($G_v$). $P$ represents other heat gains in watts. The radiator and mass terms have opposite signs in the connected bodies. Room air can therefore keep warming after valve closure for as long as its net heat input stays positive.

For room volume $V$ in m³, the simulator uses $C_a=1.2 \times 1005 \times V$ and $G_v=C_a(n_c+D n_d)/3600$. Here $n_c$ is the baseline air changes per hour, $n_d$ is the extra rate while the contact is open, and $D$ is 1 when open and 0 when closed. The replay advances these equations with midpoint integration, in steps of at most two seconds between input changes.

### How the integration chooses an opening

The installed integration runs a discrete boost-and-hold controller. The heat balances above explain why reducing the opening early can work. At each evaluation, the controller uses the measured temperature error $e=S-T_a$, where $S$ is the target, and, when available, the measured probe difference $\Delta=T_{\rm probe}-T_a$. It needs no fitted heat capacities, estimate of water flow, or numerical ODE solver. Outdoor temperature supplies the 20 °C cutoff. The configured hold percentage supplies the holding opening.

For example, consider an eligible start at a target of 21 °C and room temperature of 20.4 °C. With a 33 °C probe, $e=0.6$ °C and $\Delta=12.6$ °C. The default policy goes directly to 16% hold because the radiator is already warm. With a 25 °C probe, the same room error gives $\Delta=4.6$ °C and starts a 100% boost. The phase transitions below follow [the controller implementation](custom_components/room_heat/policy.py).

| Phase | Decision with default settings |
| --- | --- |
| Start | When room air is at least 0.2 °C below target and 15 minutes have passed since the last opening change, begin a cycle. Go straight to 16% hold if the shortfall is under 0.4 °C or the probe is at least 12 °C warmer than the room. Otherwise open to 100%. |
| Boost | Without a probe, reduce to hold after 15 minutes. With a probe, reduce after at least 15 minutes when the radiator reaches the warm threshold or the remaining shortfall is at most 0.1 °C. Boost always ends by 45 minutes of evaluated operation. |
| Hold | After at least one hour in the cycle and 30 minutes at hold, allow one four-percentage-point correction if the room differs from target by more than 0.1 °C. Increase for a cold room and decrease for a warm one. |
| Close | Close when room air exceeds the target by more than 0.2 °C. Changing the target reassesses demand. |
| Pause | Request 0% and turn reachable heads off when Heat is off, outdoor temperature is at least 20 °C, a required temperature is missing, or a configured contact is open or unknown. After closure, wait five continuous minutes before resuming. |

For example, with a 21 °C target, a room at 20.7 °C can enter hold directly. At 20.4 °C with a cold radiator it starts with a boost. The room setup lets you tune the holding opening, warm-radiator threshold, minimum boost duration and maximum selectable target. Timing and hysteresis elsewhere in the table are fixed.

## Feedback and recovery

Room Heat evaluates input changes and checks every five seconds. Active mode compares desired settings to Home Assistant readback, sends changes individually, and backs off on unconfirmed commands. A confirmed opening means that **all configured limit settings agree**. Physical valve position, water flow and heat output require separate measurement. A quiet sensor remains eligible while it reports a numeric temperature. Losing a configured probe pauses heat until it recovers.

The thermostat also exposes recent target changes and comfort-cycle results. For an uninterrupted four-hour cycle, the controller checks reports from minute 45 onward against a ±0.2 °C band. Gaps can make a result inconclusive. Persistent notifications flag repeated comfort misses, unconfirmed commands or a competing writer. A writer guard must report off before commands can resume. Configure guards for known conflicts and disable any other controller that could command the same physical head.

Room Heat saves the target, Heat/Off mode, authority and control phase across restarts. Changed room wiring or tuning starts in Observe. Users of the earlier fixed-room build should switch their rooms to Observe before upgrading, then reconfigure each entry and verify its mappings before activating it again.

## Development and license

The decision rules live in [policy.py](custom_components/room_heat/policy.py). [runtime.py](custom_components/room_heat/runtime.py) handles input events, authority, readback and retries. Run the device-free controller tests from the repository root with `python -m unittest discover -s tests -v`.

Licensed under the [Apache License 2.0](LICENSE).
