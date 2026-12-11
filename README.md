# Room Heat for Home Assistant

Use one thermometer and one target for all the radiators in a room. Room Heat opens the valves wide when the room is cold, then reduces the opening so heat left in the radiators can finish warming the room.

[Control rules](#how-the-integration-chooses-an-opening) · [Heat balances](#heat-balance-in-the-offline-simulator) · [Setup](#set-up-a-room) · [Schedules](#schedule-the-room) · [Calibration](#calibrating-a-room-from-observations) · [Troubleshooting](#troubleshooting)

## What you need

- **Home Assistant Core 2026.11 or newer.**
- **Per room** — a room thermometer and an outdoor temperature sensor or weather entity. Both °C and °F work.
- **Per radiator** — a Heat/Off thermostat with 0.5 °C setpoint steps and writable opening and closing limits from 0 to 100% in 1% steps. Room Heat was developed with SONOFF TRVZB and TRV-ZBT heads on ZHA.

Optional inputs include a radiator surface probe, a window contact and guards that detect other controllers. You can also select switches for Room Heat to turn off adaptive or external-sensing modes.

## Install

1. [Add Room Heat to HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=tadas-subonis&repository=room-heat-ha&category=integration), select **Download** and restart Home Assistant.
2. [Open setup](https://my.home-assistant.io/redirect/config_flow_start/?domain=room_heat) or go to **Settings → Devices & services → Add integration → Room Heat**.

For manual installation, copy `custom_components/room_heat` from the [repository ZIP](https://github.com/tadas-subonis/room-heat-ha/archive/refs/heads/master.zip) into your configuration’s `custom_components` folder. Restart and follow step 2.

## Set up a room

1. Create one entry per room. Add each valve and choose how its closing limit relates to its opening limit.

   | Valve convention | Opening / closing at 16% | Fully closed |
   | --- | --- | --- |
   | Complementary | 16 / 84 | 0 / 100 |
   | Matching | 16 / 16 | 0 / 0 |

2. Start in **Observe**. Set a room target and check `phase`, `reason` and `requested_opening` on the room thermostat. Observe sends no commands.
3. Save the original valve settings. Disable any other controllers or automations that write to the heads.
4. Set all valves to the same known opening. For a closed start, use the last column above. Wait for `confirmed_opening` to show 0, then select **Active**.

**To hand control back**, select **Observe**. The heads keep their last settings. Restore the saved settings before enabling another controller. If upgrading a legacy fixed-room entry, reconfigure its mappings in Observe before activating it.

## Schedule the room

Send your schedule to the **room thermostat**. Replace the example entity ID with yours. This action sets a 21 °C target on a Celsius installation.

```yaml
action: climate.set_temperature
target:
  entity_id: climate.studio_room_heat
data:
  temperature: 21
```

The room accepts 0.25 °C steps. Room Heat rounds each head’s setpoint to 0.5 °C. See the [Home Assistant API](docs/api.md) for mode and authority controls.

## How the integration chooses an opening

**Why reduce the opening while the room is still cold?** At 07:15 in the example below, the air is 0.3 °C below target, but the radiator is already 12.3 °C warmer than the air. It will keep heating the room even if the valve closes. Room Heat uses that temperature difference to decide when to ease off.

### Example valve cycle

The target is 21 °C. Both heads start closed, heating is enabled and the window has been closed for at least five minutes. These readings illustrate the default rules.

| Time | Room | Radiator probe | Decision | Each head |
| --- | ---: | ---: | --- | --- |
| 07:00 | 20.4 °C | 25 °C | Cold room and cool radiator → boost | 100%, Heat |
| 07:15 | 20.7 °C | 33 °C | Warm radiator → hold | 16%, Heat |
| 07:35 | 21.3 °C | 32 °C | Above the upper limit → close | 0%, Heat |
| 07:55 | 20.8 °C | 28 °C | Small shortfall → skip boost | 16%, Heat |
| 08:00 | — | — | Window opens → pause | 0%, Off |

### The decision rules

The [controller](custom_components/room_heat/policy.py) remembers its phase and when it last moved the valves. It checks inputs on changes and every five seconds. Two differences drive the decisions, both in °C.

```math
e = S - T_a, \qquad \Delta = T_{\rm probe} - T_a
```

Here $S$ is the target and $T_a$ is room air temperature. A positive $e$ means the room is cold. A large $\Delta$ indicates stored heat in the radiator.

| Phase | Default rule |
| --- | --- |
| Idle | Start when $e \ge 0.2$ and at least 15 minutes have passed since the last opening change. Go straight to hold if $e < 0.4$ or $\Delta \ge 12$. Otherwise boost. |
| Boost (100%) | After 15 minutes, switch to hold if $\Delta \ge 12$, $e \le 0.1$, or no probe is configured. Switch by 45 minutes regardless. |
| Hold (16%) | After 60 minutes in the cycle **and** 30 minutes in hold, make at most one correction. Add four percentage points if $e > 0.1$ or subtract four if $e < -0.1$. |

**Close** when the room exceeds the target by more than 0.2 °C. The heads stay in Heat mode. The gap between closing and restarting prevents small temperature fluctuations from repeatedly moving the valves. A target change resets the phase and triggers an immediate check.

**Pause** takes priority. Off mode, outdoor temperature at or above 20 °C, a missing required reading (including a configured probe), or an open or unknown window contact requests 0% and switches reachable heads off. Heating requires five continuous minutes of closed contact.

### From a decision to a valve command

The [runtime](custom_components/room_heat/runtime.py) separates calculation from control. In **Observe**, it publishes demand without writing to the heads. To enter **Active**, the room must own its thermostat, all configured competing controllers must be off and the valve limits must agree. Room Heat adopts that opening. If ownership fails later, writes stop.

At 07:15 the requested opening is 16%. For a complementary head, the runtime compares the reported limits with 16 and $100-16=84$. It sends only changes, then checks the reported settings again. A successful Home Assistant call, matching valve limits and actual water flow are three different observations.

## Heat balance in the offline simulator

The live controller uses the rules above. The following two models help explain and test them offline. The first tracks **where heat goes**. The second estimates **how room temperature responds to a sequence of valve settings**.

### Why does a radiator keep heating after closure?

The simulator tracks four temperatures: two radiators $R_1,R_2$, room air $T_a$ and the walls and furnishings $T_m$. Each stores energy. Its heat capacity $C$ (J/K) tells us how much energy raises its temperature by one degree. Conductance $G$ (W/K) tells us how much power flows per degree of temperature difference.

```math
\underbrace{C\frac{dT}{dt}}_{\text{rate of energy storage}}
= \underbrace{\sum_j G_j(T_j-T)}_{\text{net heat transfer}} + \underbrace{P}_{\text{other heat input}}
```

Time is in seconds, so every term is in watts. A hotter neighbour contributes heat. A colder one removes it.

**Radiator.** Water at temperature $T_s$ supplies heat through the valve. The model approximates water-side conductance as $H u_i$, where $H$ is its full-open value and $u_i$ is the opening fraction. The radiator transfers heat to the air through conductance $G_r$.

```math
C_r\frac{dR_i}{dt}=\underbrace{H u_i(T_s-R_i)}_{\text{from water}}
-\underbrace{G_r(R_i-T_a)}_{\text{to air}}
```

Take the **07:15** readings and treat the probe as the radiator temperature. With illustrative values $T_s=55$ °C, $H=55$ W/K and $G_r=16$ W/K, the radiator gives the room $16(33-20.7)=196.8$ W.

| Valve setting at that instant | Power from water | Power to air | Net power stored in radiator |
| --- | ---: | ---: | ---: |
| 100% | 1,210 W | 196.8 W | +1,013.2 W |
| 16% | 193.6 W | 196.8 W | −3.2 W |
| 0% | 0 W | 196.8 W | −196.8 W |

Changing the valve immediately changes the input. The output changes as the metal cools. **At 16% the radiator is already cooling slightly while still warming the air.** The example assumes a linear valve response. A real 16% limit need not produce 16% of full flow.

**Walls and furnishings.** When the air warms first, the interior absorbs heat. When the air cools first, the same term changes sign.

```math
C_m\frac{dT_m}{dt}=G_m(T_a-T_m)
```

**Room air.** Add both radiators, the interior, outdoor exchange and other gains $P$ such as sunlight. The radiator term appears with the opposite sign here because energy leaving the radiator enters the air.

```math
C_a\frac{dT_a}{dt}=\sum_{i=1}^{2} G_r(R_i-T_a)+G_m(T_m-T_a)+(G_e+G_v)(T_o-T_a)+P
```

$G_e$ describes heat transfer through the building envelope. $G_v$ describes ventilation. When outdoor temperature $T_o$ is below room temperature, opening a window increases the loss.

For volume $V$ in m³, air density 1.2 kg/m³ and specific heat 1,005 J/(kg·K), the simulator uses

```math
C_a=1.2\times1005\times V,\qquad G_v=C_a\frac{n_c+D n_d}{3600}.
```

$n_c$ is the baseline air changes per hour. An open window ($D=1$) adds $n_d$. Dividing by 3,600 converts the rate to seconds⁻¹.

### How long does stored heat last?

Hold supply temperature, room temperature and opening constant. Collect the terms in $R_i$ in the radiator equation to get $dR_i/dt=(R_\infty-R_i)/\tau_r$, where

```math
R_\infty=\frac{H u_i T_s+G_r T_a}{H u_i+G_r},\qquad
\tau_r=\frac{C_r}{H u_i+G_r}.
```

The equilibrium $R_\infty$ is where input equals output. The time constant $\tau_r$ sets the speed of approach.

```math
R_i(t)=R_\infty+[R_i(0)-R_\infty]e^{-t/\tau_r}
```

Close the valve and $u_i=0$. Now $R_\infty=T_a$ and $\tau_r=C_r/G_r$. After one time constant, 37% of the original temperature gap remains. The gap halves every $\tau_r\ln 2$ seconds.

### Formulas derived from the heat balances

For replaying recorded openings, we can simplify the room to two quantities. $T$ is air temperature in °C. $q$ is the combined heating contribution in °C/h, the rate at which the radiators alone would warm the room. **Time is now in hours.**

```math
\frac{dq}{dt}=a(gu-q),\qquad \frac{dT}{dt}=q-k(T-E)
```

- **Heating.** At a shared opening $u$, the heating contribution approaches $gu$. Here $g$ is the full-opening gain in °C/h and $a=1/\tau$ sets the response speed.
- **Cooling.** With no radiator heat, the room approaches $E$ at rate $k$ (h⁻¹). $E$ includes background gains and can differ from outdoor temperature.

**What opening holds the target?** At steady state both derivatives vanish. Substituting $q=gu$ into the room equation gives

```math
T_\infty=E+\frac{gu}{k},\qquad u_h=\frac{k(S-E)}{g}.
```

For example, if $E=17$ °C, $S=21$ °C and $k=0.12$ h⁻¹, the room loses $0.12(21-17)=0.48$ °C/h at target. With $g=3$ °C/h, the balancing opening is $0.48/3=0.16$, or **16%**. These illustrative values explain the calculation. The integration uses the configured hold percentage. A result outside $[0,1]$ means the valves alone cannot maintain that target under the assumed conditions.

**What happens before equilibrium?** For constant $u$, solve the first equation from initial heat rate $q_0$. Substitute the result into the second and integrate from temperature $T_0$.

```math
\begin{aligned}
q(t)&=gu+(q_0-gu)e^{-at},\\
T(t)&=T_\infty+(T_0-T_\infty)e^{-kt}
       +(q_0-gu)\frac{e^{-at}-e^{-kt}}{k-a}.
\end{aligned}
```

The last term accounts for heat carried over from the previous opening. It vanishes if $q_0=gu$. For $k=a$, replace the fraction by its limit $t e^{-kt}$.

- **Peak after closure.** Set $u=0$. The room keeps warming while $q_0e^{-at}>k[T(t)-E]$. It peaks when the two sides become equal as heating falls below losses.
- **Boost for a deadline.** Run the solution at full opening for $s$ hours. Carry **both** $T$ and $q$ into a hold interval of length $D-s$ for deadline $D$. If the no-boost and full-boost results bracket the target, use bisection on $s$ to solve $T(D;s)=S$.

## Calibrating a room from observations

Room Heat uses your settings from day one. Calibration is optional, offline work with recorder history. Start with one question and use actual sensor timestamps. A five-second controller check adds no new thermometer reading.

| Question | What to measure |
| --- | --- |
| How quickly does the room cool? | After the radiators cool, fit $T(t)=E+(T_0-E)e^{-kt}$ with windows closed and valves at zero. |
| How long does the radiator stay hot? | With steady room air and closed valves, record two falling, positive probe-to-air gaps. |
| Is the hold opening right? | Compare drift during sustained partial openings in similar weather. Raise hold slightly for persistent cooling and lower it for persistent warming. |
| Does boost cause overshoot? | Compare the peak and recovery time across similar starts. Try a shorter minimum boost or a lower warm-probe threshold, one change at a time. |

For a closed radiator, divide the exponential cooldown equation at two times to cancel the initial gap. Taking logarithms gives

```math
\widehat{\tau}_r=\frac{t_2-t_1}{\ln(\Delta_1/\Delta_2)}.
```

If the gap falls from 12 °C to 6 °C in 42 minutes, the time constant is $42/\ln 2\approx61$ minutes. This estimates $C_r/G_r$. Separating the two requires another measurement.

In one room, 15 cooldowns gave a median of **61 minutes** and a range of **51–130 minutes**. A separate three-reading warm-up fit gave a **6.5-minute** lag. The first measures surface cooling, the second estimates how quickly heating affects room air in the simplified model. Substituting one for the other would change the forecast.

[See the data selection, fitting procedure and validation results](docs/calibration.md). The historical tests did not establish ±0.2 °C forecast accuracy.

## Troubleshooting

- **No movement?** Check for Observe mode, a pause or a competing controller. Check sensor timestamps too. Quiet sensors keep their last numeric reading.
- **Did the command reach every valve?** Compare `requested_opening` with `confirmed_opening`. Confirmation means all heads report matching limits. It doesn’t measure water flow.
- **Repeated misses or unconfirmed commands?** [Trace a decision in the debug log](#trace-a-decision).

### Trace a decision

Enable debug logging for Room Heat, reproduce the issue and filter the Core log by room name. Disable debug logging afterwards to stop recording every five-second check.

- `custom_components.room_heat.policy` shows which readings, thresholds and timers led to the decision.
- `custom_components.room_heat.runtime` shows ownership checks, requested settings, cached mismatches, backoff, command attempts and readbacks. Check for a matching readback even if the Home Assistant service call succeeded.

[Developer guide and tests](docs/api.md) · [Apache License 2.0](LICENSE)
