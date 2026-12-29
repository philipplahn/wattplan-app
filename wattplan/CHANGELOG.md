# Changelog

## 0.6.0

- No change in plans, answers or sensors. The solver is now shared with an integration for Home Assistant, which is published on its own.
- Clearer names and descriptions of some options.
- WattPlan now has a licence: MIT.

## 0.5.1

- WattPlan works with any currency, as long as every price uses the same one. The new option `currency` sets the unit of `sensor.wattplan_cost`, SEK by default. Nothing is converted, and plans and costs are the same as before.
- With another currency than SEK, also change `wear_cost_per_kwh`, `ev_keep_charging_margin` and `reserve_shortfall_cost`. With EUR, set them to about a tenth. See the Documentation tab.
- The option `mip_gap_abs_sek` is now called `mip_gap_abs`, with the same default. If you have changed it, set it again: the old value is ignored.

## 0.5.0

- The car's extra energy can wait past `ready_by`, for tomorrow's sun or cheap hours. Send `extra_ready_by` in `ev`, but only when the car stays connected until then.
- The car can follow the sun. Send `power_adjustable` in `ev` when your automation can set the charge power. The power to set is `ev_limit_w` in the answer and the attribute `limit_w` of `sensor.wattplan_ev_power`. When it is `null`, or the sensor is unavailable, go back to full power.
- New `ev_sun_wh` in the answer, and the attribute `sun_wh`: how much of the car's energy comes from solar surplus.
- The attributes of a sensor are now sent before its state, so that an automation never reads old ones when the state changes.
- Without the two new fields, plans and costs are the same as before. See the Documentation tab.

### Fixed

- The plan failed, with status `error`, when solar and load were almost but not exactly equal in a quarter-hour. The solver does not accept numbers that close to 0. The same could happen when the battery was a rounding error above `soc_max`, and with limits very close to 0.

## 0.4.0

- The car can be part of the plan. Send the new object `ev` to `/plan` and `/evaluate`, in one of two modes: `external`, when something else decides when the car charges, or `planned`, when WattPlan works it out. Without `ev`, plans and costs are the same as before. See the Documentation tab.
- New sensor `sensor.wattplan_ev_power`, with the option `name_ev_power`.
- New `/ev/compare`, which shows what a finished charging session cost and what `planned` mode would have made of it.
- New options `ev_max_power_w`, `ev_min_power_w` and `ev_keep_charging_margin`.
- Fixed: in rare cases the sensors moved to the next quarter-hour up to 10 seconds late.

## 0.3.0

- `soc_final` is now a minimum. The plan may end above it, up to `soc_max`, when that is cheaper. `soc_final_shortfall` only counts a plan that ends below it.
- New option `min_battery_power_w`, 500 W by default. In each quarter-hour the battery rests or runs at least at this power, instead of at a power so low that it cannot follow it, for example when the reserve falls slowly. Set it to 0 to turn it off.
- `power_change_cost` is now 0 (off) by default. It only made the battery switch less often between running and resting, which is harmless. If you have saved the options before, your old value may be kept: set it to 0 on the Configuration tab.

## 0.2.0

- First version as a Home Assistant app.
