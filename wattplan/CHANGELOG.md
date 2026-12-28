# Changelog

## 0.3.0

- `soc_final` is now a minimum. The plan may end above it, up to `soc_max`, when that is cheaper. `soc_final_shortfall` only counts a plan that ends below it.
- New option `min_battery_power_w`, 500 W by default. In each quarter-hour the battery rests or runs at least at this power, instead of at a power so low that it cannot follow it, for example when the reserve falls slowly. Set it to 0 to turn it off.
- `power_change_cost` is now 0 (off) by default. It only made the battery switch less often between running and resting, which is harmless. If you have saved the options before, your old value may be kept: set it to 0 on the Configuration tab.

## 0.2.0

- First version as a Home Assistant app.
