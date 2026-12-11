# Calibrating a room from observations

[Back to room settings](../README.md#calibrating-a-room-from-observations) · [Model equations](../README.md#heat-balance-in-the-offline-simulator)

Use Home Assistant recorder history for this optional offline analysis. Room Heat won’t fit parameters or apply estimates for you.

## What to record

Keep timestamps, room and outdoor temperatures, window state, target, mode and each valve’s reported opening. Use actual sensor updates. A five-second controller check doesn’t produce a new thermometer reading.

| Find a period when… | Use it to estimate… |
| --- | --- |
| The window is closed, valves are at zero and radiators have cooled | Room cooling rate $k$ and background equilibrium $E$ |
| Cold radiators start heating, with several fresh readings across the rise | Combined heat gain $g$ and response lag $\tau$. A surface probe helps. |
| Valves close and the probe stays warmer than the room | Radiator cooldown time $C_r/G_r$ |
| Valves stay partly open near the target | Holding gain. Repeat at different openings and outdoor temperatures. |

Record supply temperature if available. Mark changes in supply, sun, cooking and ventilation. Room volume helps estimate air heat capacity. If both valves always move together and you only measure room air, fit their combined output. To separate them, use individual probes or vary the valves independently.

## Estimate cooling times

**Room.** Fit $T(t)=E+(T_0-E)e^{-kt}$ at the actual reading times. In one overnight run, 14 changed readings over 6½ hours gave an equilibrium of 22.22 °C and a cooling time of 1.73 hours ($1/k$).

**Radiator.** With valves closed and room temperature nearly steady, subtract room temperature from each probe reading. For two positive gaps $\Delta_1>\Delta_2$, use

```math
\widehat{\tau}_r=\frac{t_2-t_1}{\ln(\Delta_1/\Delta_2)}.
```

This estimates the ratio $C_r/G_r$. Separating capacity and conductance takes another measurement, such as known capacity or thermal power.

In one room, 15 cooldowns gave a median of **61 minutes** (51–130 minutes). Probe lag and changing conditions contribute to that spread. To reproduce the selection, require all of the following.

- Window closed and both heads reporting zero throughout.
- At least three probe readings spanning 20 minutes or more, with room readings no more than 20 minutes old.
- Initial gap of at least 5 °C and a smaller, positive final gap.

## Estimate gain and lag

Replay the recorded openings with the [two-state model](../README.md#formulas-derived-from-the-heat-balances). For each candidate lag, choose the gain that minimizes the sum of squared room-temperature errors.

One three-reading warm-up gave $g=3.185$ °C/h and $\tau=6.5$ minutes using the overnight cooling estimates. This lag describes how the room responds to heating. The 61-minute figure measures how the radiator surface cools.

**One warm-up is weak evidence.** Changing the cooling assumptions moved the estimated hold opening from 23% to 14.5% with almost the same fit. Check recovery time, overshoot and drift on separate cycles before choosing settings.

## Check the fit on later days

Three time constants capture about 95% of a first-order change under steady conditions. That tells you how long to watch one event. It can’t tell you how many days of data you need.

1. Fit whole cooldowns, warm-ups and holds. Leave later days out of the fit.
2. Keep the coefficients fixed and replay those later valve openings. Compare room-temperature error, peak and timing with a baseline that keeps the initial temperature constant.
3. Add a day and refit. Check that estimates stay stable and predictions meet your tolerance across cold starts, warm starts and different weather.

In two held-out episodes from the same day, the four-state simulator beat the baseline only once. These results don’t establish ±0.2 °C forecast accuracy.

| Root mean square error | Episode 1 | Episode 2 |
| --- | --- | --- |
| Four-state model | 0.58 °C | 0.93 °C |
| Constant temperature | 0.49 °C | 1.08 °C |
